import fs from 'node:fs';
import os from 'node:os';
import { parseYaml } from '../../../../hooks/shared/yaml.mjs';
import { spawnSync } from 'node:child_process';
import { figureAssets, figureReferences, figureFiles, validateDraftFigureSources } from './figures.mjs';
import { fenceRanges } from './story-doc.mjs';
import { markdownLinks } from '../../../../hooks/shared/markdown-links.mjs';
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

function readJsonChecked(file) {
  if (!fs.existsSync(file)) return { ok: false, missing: true, doc: null, error: null };
  try {
    return { ok: true, missing: false, doc: JSON.parse(fs.readFileSync(file, 'utf8')), error: null };
  } catch (e) {
    return { ok: false, missing: false, doc: null, error: String(e?.message ?? e) };
  }
}

function listUpdateRecords(paths) {
  const dir = path.join(paths.srcDir, 'updates');
  if (!fs.existsSync(dir)) return [];
  const rows = [];
  for (const ent of fs.readdirSync(dir, { withFileTypes: true }).sort((a, b) => a.name.localeCompare(b.name))) {
    if (!ent.isDirectory()) continue;
    const file = path.join(dir, ent.name, 'record.json');
    if (!fs.existsSync(file)) continue;
    try {
      const rec = JSON.parse(fs.readFileSync(file, 'utf8'));
      rows.push({
        update_id: rec.update_id ?? ent.name,
        status: rec.status ?? 'open',
        request: rec.input?.request ?? null,
        targets: Array.isArray(rec.input?.targets) ? rec.input.targets : [],
        sources: Array.isArray(rec.input?.sources) ? rec.input.sources : [],
        started_at: rec.started_at ?? null,
        closed_at: rec.closed_at ?? null,
        pending: Array.isArray(rec.pending) ? rec.pending : [],
        owned_targets: Object.keys(rec.ownedAfter ?? {}),
        record: rec,
      });
    } catch (e) {
      rows.push({ update_id: ent.name, status: 'corrupt', error: String(e?.message ?? e), record: null });
    }
  }
  return rows;
}

function locateAnchor(storyText, anchor) {
  const lines = String(storyText ?? '').split(/\r?\n/);
  const fenced = new Set();
  for (const f of fenceRanges(lines)) {
    for (let i = f.from; i <= f.to; i += 1) fenced.add(i);
  }
  // 将正文按空行/标题/围栏边界切分为独立段落，支持区分同段改动与异段人改
  const linePara = new Array(lines.length).fill(-1);
  const paraLines = [];
  const lineSection = new Array(lines.length).fill('');
  let curSection = '';
  let curPara = -1;
  for (let i = 0; i < lines.length; i += 1) {
    const line = lines[i];
    if (fenced.has(i)) {
      if (curPara < 0 || !fenced.has(i - 1)) {
        curPara = paraLines.length;
        paraLines.push([]);
      }
      paraLines[curPara].push(line);
      linePara[i] = curPara;
      lineSection[i] = curSection;
      continue;
    }
    if (/^[ \t]*$/.test(line)) {
      curPara = -1;
      lineSection[i] = curSection;
      continue;
    }
    if (/^#{1,6}\s+/.test(line)) {
      curSection = line.trim();
      curPara = paraLines.length;
      paraLines.push([line]);
      linePara[i] = curPara;
      lineSection[i] = curSection;
      curPara = -1;
      continue;
    }
    if (curPara < 0 || fenced.has(i - 1)) {
      curPara = paraLines.length;
      paraLines.push([]);
    }
    paraLines[curPara].push(line);
    linePara[i] = curPara;
    lineSection[i] = curSection;
  }
  const paraHashes = paraLines.map(p => sha256Hex(Buffer.from(p.join('\n'), 'utf8')));
  const matches = [];
  for (let i = 0; i < lines.length; i += 1) {
    if (lines[i].includes(anchor)) {
      const pIdx = linePara[i];
      matches.push({
        line: i + 1,
        text: lines[i],
        section: lineSection[i],
        paragraph_sha256: pIdx >= 0 ? paraHashes[pIdx] : sha256Hex(Buffer.from(lines[i], 'utf8')),
      });
    }
  }
  return matches;
}

function compareUpdateBaseline(paths, { lastClosedRecord = null, currentRecord = null, storyExists = false, storyText = '', inventory = null } = {}) {
  const changed = [];
  const unchanged = [];
  const missingEvidence = [];
  const currentStorySha = storyExists ? sha256Hex(Buffer.from(storyText, 'utf8')) : null;

  let currentAssets = [];
  if (storyExists) {
    try { currentAssets = figureAssets(paths.featureRoot, storyText); }
    catch (e) { missingEvidence.push(`当前正文引用图核查受阻：${e.message}`); }
  }

  let baselineInfo = { exists: false, update_id: null, closed_at: null, story_sha256: null };
  if (lastClosedRecord) {
    const baseStoryEntry = lastClosedRecord.ownedAfter?.[STORY] ?? lastClosedRecord.before?.[STORY] ?? null;
    const baseStorySha = hash(baseStoryEntry);
    baselineInfo = {
      exists: true,
      update_id: lastClosedRecord.update_id ?? null,
      closed_at: lastClosedRecord.closed_at ?? null,
      story_sha256: baseStorySha,
    };
    if (storyExists && baseStorySha) {
      if (currentStorySha === baseStorySha) unchanged.push({ kind: 'story', path: STORY, sha256: currentStorySha });
      else changed.push({ kind: 'story', path: STORY, reason: '正文较上次已关闭更新已变化', before_sha256: baseStorySha, current_sha256: currentStorySha });
    } else if (!storyExists && baseStorySha) {
      changed.push({ kind: 'story', path: STORY, reason: '原正文在当前工作区缺失', before_sha256: baseStorySha, current_sha256: null });
    }
    let baseAssets = [];
    if (baseStoryEntry?.bytes) {
      const baseRefs = new Map();
      for (const a of lastClosedRecord.originalAssets ?? []) if (a?.path) baseRefs.set(a.path, a.sha256);
      for (const [rel, entry] of Object.entries(lastClosedRecord.ownedAfter ?? {})) {
        if (rel === STORY) continue;
        if (entry?.sha256) baseRefs.set(rel, entry.sha256);
        else baseRefs.delete(rel);
      }
      baseAssets = [...baseRefs.entries()].map(([p, s]) => ({ path: p, sha256: s }));
    }
    const baseMap = new Map(baseAssets.map(a => [a.path, a.sha256]));
    const curMap = new Map(currentAssets.map(a => [a.path, a.sha256]));
    for (const [p, curSha] of curMap) {
      const prevSha = baseMap.get(p);
      if (!prevSha) changed.push({ kind: 'figure', path: p, reason: '新增引用图或资源', before_sha256: null, current_sha256: curSha });
      else if (prevSha !== curSha) changed.push({ kind: 'figure', path: p, reason: '引用图或资源内容已变化', before_sha256: prevSha, current_sha256: curSha });
      else unchanged.push({ kind: 'figure', path: p, sha256: curSha });
    }
    for (const [p, prevSha] of baseMap) {
      if (!curMap.has(p)) changed.push({ kind: 'figure', path: p, reason: '原引用图已移除或不再引用', before_sha256: prevSha, current_sha256: null });
    }
  } else {
    missingEvidence.push('无历史已关闭更新基线（不得将缺基线或首次盘点误判为未变）');
  }

  if (currentRecord?.before) {
    for (const [rel, beforeEntry] of Object.entries(currentRecord.before)) {
      let curSha = null;
      try { curSha = hash(snapshot(target(paths, rel))); } catch { curSha = null; }
      const bSha = hash(beforeEntry);
      if (bSha !== curSha) {
        changed.push({ kind: 'in_progress_target', path: rel, reason: '本轮冻结后目标文件已变化', before_sha256: bSha, current_sha256: curSha });
      }
    }
  }

  const materialsRead = readJsonChecked(paths.materialsPath);
  const materialsDoc = materialsRead.ok ? materialsRead.doc : null;
  const materialsItems = Array.isArray(materialsDoc?.items) ? materialsDoc.items : [];
  if (materialsRead.error) {
    missingEvidence.push(`AR/story-src/materials.json 读取失败：${materialsRead.error}`);
  } else if (!materialsDoc) {
    missingEvidence.push('未发现 AR/story-src/materials.json 材料台账');
  } else if (lastClosedRecord?.closed_at) {
    const baseTime = Date.parse(lastClosedRecord.closed_at);
    for (const it of materialsItems) {
      const at = Date.parse(it.imported_at ?? it.updated_at ?? '');
      if (!Number.isNaN(baseTime) && !Number.isNaN(at) && at > baseTime) {
        changed.push({
          kind: 'material',
          path: it.source?.path ?? it.key ?? 'unknown',
          reason: '上次更新关闭后新导入或更新的材料',
          before_sha256: null,
          current_sha256: it.source?.sha256 ?? null,
        });
      }
    }
  }

  const fetchedRead = readJsonChecked(path.join(paths.srcDir, 'fetched.json'));
  const fetchedDoc = fetchedRead.ok ? fetchedRead.doc : null;
  if (fetchedRead.error) {
    missingEvidence.push(`AR/story-src/fetched.json 读取失败：${fetchedRead.error}`);
  }
  let systemFetch = null;
  if (fetchedDoc && Array.isArray(fetchedDoc.items)) {
    const byStatus = { fetched: [], same: [], absent: [], failed: [] };
    for (const it of fetchedDoc.items) {
      const st = byStatus[it.status] ? it.status : 'failed';
      byStatus[st].push({ name: it.name, ticket: it.ticket ?? null, saved: it.saved ?? null, sha256: it.sha256 ?? null, note: it.note ?? null });
    }
    systemFetch = {
      fetched_at: fetchedDoc.fetchedAt ?? null,
      delivery_return: fetchedDoc.delivery_return === true,
      review_out: fetchedDoc.review_out ?? null,
      ...byStatus,
    };
    for (const f of byStatus.failed) {
      missingEvidence.push(`系统件取得失败：${f.name}（${f.note ?? '原因未知'}）`);
    }
    for (const item of byStatus.fetched) {
      changed.push({
        kind: fetchedDoc.delivery_return && item.name === 'AR-design.md' ? 'delivery_return' : 'system_fetch',
        path: item.saved ?? item.name,
        reason: fetchedDoc.delivery_return && item.name === 'AR-design.md' ? '系统交付回流稿' : '系统最新取材件',
        before_sha256: null,
        current_sha256: item.sha256 ?? null,
      });
    }
  }

  const invItems = Array.isArray(inventory?.items) ? inventory.items : [];
  const pendingInbox = invItems.filter(it => it?.state === 'pending');
  for (const p of pendingInbox) {
    changed.push({ kind: 'pending_inbox', path: p.path, reason: p.previous_sha256 ? '收件箱已有原件内容已变化，待导入' : '收件箱待导入新件', before_sha256: p.previous_sha256 ?? null, current_sha256: p.sha256 ?? null });
  }
  for (const u of invItems.filter(it => it?.state === 'unknown')) {
    missingEvidence.push(`收件箱条目不可读或状态未知：${u.path}（${u.reason ?? '未知原因'}）`);
  }
  for (const m of Array.isArray(inventory?.missing) ? inventory.missing : []) {
    missingEvidence.push(`已登记原件当前不在收件箱：${m.path}（${m.reason ?? '未推断删除'}）`);
  }
  for (const g of Array.isArray(inventory?.gaps) ? inventory.gaps : []) {
    missingEvidence.push(`收件箱盘点缺口：${g.path ?? ''} ${g.reason ?? ''}`.trim());
  }

  return {
    baseline: baselineInfo,
    has_prior_closed_baseline: baselineInfo.exists,
    current_story_sha256: currentStorySha,
    current_figures: currentAssets.map(a => ({ id: a.id, path: a.path, sha256: a.sha256 })),
    materials_count: materialsItems.length,
    system_fetch: systemFetch,
    pending_inbox: pendingInbox,
    changed,
    unchanged,
    missing_evidence: missingEvidence,
  };
}

export function updateStatusInventory(paths, { inventory = null, hostContext = null, adoptedMaterials = null } = {}) {
  const all = listUpdateRecords(paths);
  const open = all.filter(r => r.status === 'open');
  const closed = all.filter(r => r.status === 'closed').sort((a, b) => String(a.closed_at ?? '').localeCompare(String(b.closed_at ?? '')) || a.update_id.localeCompare(b.update_id));
  const corrupt = all.filter(r => r.status === 'corrupt');
  const lastClosed = closed.at(-1) ?? null;
  const storyExists = fs.existsSync(paths.storyPath);
  const storyText = storyExists ? fs.readFileSync(paths.storyPath, 'utf8') : '';
  const comparison = compareUpdateBaseline(paths, {
    lastClosedRecord: lastClosed?.record ?? null,
    currentRecord: open.length === 1 ? open[0].record : null,
    storyExists,
    storyText,
    inventory,
  });

  const stripRecord = ({ record: _r, ...meta }) => meta;
  const openSummaries = open.map(stripRecord);
  const pending = [];
  const nextActions = [];

  if (corrupt.length) {
    pending.push(`存在损坏的更新记录：${corrupt.map(c => c.update_id).join('、')}`);
  }
  if (openSummaries.length === 1) {
    pending.push(`存在在途更新 ${openSummaries[0].update_id}（${openSummaries[0].request ?? '无摘要'}）`);
    nextActions.push(`续办已有更新：传 --update-id ${openSummaries[0].update_id} 核对 prepare / feedback / close，不得另建重复记录覆盖`);
  } else if (openSummaries.length > 1) {
    pending.push(`存在 ${openSummaries.length} 个并发在途更新（${openSummaries.map(o => o.update_id).join('、')}），请按差异明确指定 --update-id`);
    nextActions.push('按 open_updates 差异列表显式指定 --update-id 续办目标更新，禁止按文件修改时间猜单');
  }
  if (comparison.pending_inbox.length) {
    pending.push(`收件箱尚有 ${comparison.pending_inbox.length} 份待导入件`);
    nextActions.push('先确认本轮材料范围并对待导入件执行 import，复盘无剩余待导入件后再比较与决定下一步');
  }
  if (!storyExists) {
    pending.push(`当前无已落盘 Story 正文（${STORY} 不存在），走无稿盘点路径：不造空稿、不分配更新编号、不记独立更新完成`);
    if (hostContext?.origin_request) {
      nextActions.push(`本单隶属既有受管 Goal（${hostContext.origin_request}），请将本轮新事实沿原运行与原生下一步交回原责任方，禁止独立出版替代工程验收`);
    } else if (hostContext?.request_file) {
      nextActions.push(`沿原请求 ${hostContext.request_file} 与当前正式设计入口承接本轮材料与变更，确认接收后再决定是否成稿`);
    } else {
      nextActions.push('先完成材料导入并沿原生需求受理或设计入口承接，不得先调用 update inputs 造空稿开轮');
    }
  } else if (!openSummaries.length && !comparison.pending_inbox.length) {
    nextActions.push('本轮材料确认无待导入件后，仅在需要编辑既有稿时再以最终 sources/targets/opinions 调用一次 --action inputs 冻结写集');
  }

  return {
    ok: true,
    readonly: true,
    mode: storyExists ? 'draft_inventory' : 'no_draft_inventory',
    feature: paths.feature,
    update_id: null,
    has_story: storyExists,
    story_path: STORY,
    story_sha256: comparison.current_story_sha256,
    subject: {
      feature: paths.feature,
      output_root: paths.featureRel ?? null,
      request_file: hostContext?.request_file ?? null,
      design_admitted: hostContext?.design_admitted ?? null,
      canonical_cu_ids: hostContext?.canonical_cu_ids ?? [],
      publication_mode: hostContext?.publication_mode ?? null,
      origin_request: hostContext?.origin_request ?? null,
    },
    host_context: hostContext,
    resume_point: openSummaries.length === 1 ? openSummaries[0] : null,
    open_updates: openSummaries,
    last_closed_update: lastClosed ? stripRecord(lastClosed) : null,
    corrupt_updates: corrupt.map(stripRecord),
    inventory,
    adopted_materials: adoptedMaterials,
    comparison,
    pending,
    next_actions: nextActions,
  };
}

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

// 采纳依据必须是另一份原件。路径经真实目录解析，硬链接按同一文件认，原话可以相同。
function decisionSource(paths,change,authority) {
  if (typeof authority!=='string' || !authority.trim()) throw new Error('缺原决定方的独立依据');
  const resolve = ref=>resolveAuthorizedPath(paths.root,[paths.root],ref);
  const file=resolve(authority);
  const stat=fs.statSync(file,{bigint:true,throwIfNoEntry:false});
  if (!stat?.isFile() || !stat.size) throw new Error('决定原件缺失或为空 '+authority);
  const exclude=[
    ...Object.keys(change.before).map(rel=>target(paths,rel)),
    ...change.input.sources, change.input.base,
    path.join(paths.srcDir,'updates',change.update_id,'record.json')
  ];
  for (const ref of exclude.filter(Boolean)) {
    const other=resolve(ref);
    const identity=fs.statSync(other,{bigint:true,throwIfNoEntry:false});
    if (file===other || (identity && stat.ino!==0n && identity.ino===stat.ino && identity.dev===stat.dev))
      throw new Error('决定依据 '+authority+' 指向本轮目标、记录、来稿或被评版，请引用原决定方的独立原件');
  }
  return {authority_path:path.relative(paths.root,file).split(path.sep).join('/'),authority_sha256:sha256Hex(fs.readFileSync(file))};
}

export function updateInputs(paths,id,request,data={}) {
  const {file,record} = updateRecord(paths,id);
  const {targets=[STORY],sources=[],opinions=[],base=null} = data;
  const input = {request,targets,sources,opinions,base,actor:data.actor ?? null};
  if (record) {
    if (canonicalJson(input)!==canonicalJson(record.input)) {
      const hasOwned = Object.keys(record.ownedAfter ?? {}).length > 0;
      throw new Error(hasOwned ? '更新编号已有写后归属，绝不接受换输入覆盖，请另选编号' : '更新编号已用于其他输入，请另选编号');
    }
    return updatePrepare(paths,record);
  }
  if (!request?.trim() || !Array.isArray(targets) || !targets.length || new Set(targets.map(t=>String(t).toLowerCase())).size!==targets.length || !Array.isArray(sources) || !Array.isArray(opinions))
    throw new Error('请提供更新原话和目标清单');
  const before = capture(paths,[...new Set([STORY,...targets])]);
  if (!before[STORY]) throw new Error('当前稿缺失 ' + STORY + '（无稿路径请先用不带 --update-id 的只读 status 盘点并沿原请求/设计入口承接，不得造空稿开轮）');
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
    const hasExternalBase = Boolean(input.base || row.external);
    const base = reviewed ?? (!hasExternalBase ? before[STORY] : null);
    const originalMatches = base ? locateAnchor(textOf(base), row.anchor) : [];
    const localMatches = current[STORY] ? locateAnchor(textOf(current[STORY]), row.anchor) : [];
    const missingBaseVersion = Boolean(hasExternalBase && !/^[0-9a-f]{64}$/i.test(String(row.version ?? '')));
    const liveConflict = !base || missingBaseVersion || (row.version && row.version !== hash(base))
      ? '外来批注缺被评版底稿或被评版本摘要不符'
      : originalMatches.length !== 1 || localMatches.length !== 1 || originalMatches[0].text !== localMatches[0].text ? '定位不唯一或同段已改' : null;
    const decision = decisions[index];
    let pending = !decision || decision.outcome==='pending';
    let effectiveConflict = decision ? decision.conflict : liveConflict;
    let needsDecision = row.kind==='behavior' || Boolean(effectiveConflict);
    if (!pending && !change.status) {
      // 核对决策绑定条件：retained/equivalent 须复核锚点与同段未被改写或消失；被评版变化时一律失效
      if (decision.evaluated_base_sha256 && hash(base) !== decision.evaluated_base_sha256) {
        pending = true;
        effectiveConflict = '被评底稿已在裁定后变化';
        needsDecision = true;
        issues.push(`意见 ${index} 原 ${decision.outcome} 决定绑定的被评底稿已变化，请重新核对并 feedback`);
      } else if (decision.outcome === 'retained' || decision.outcome === 'equivalent') {
        let staleWhy = null;
        if (decision.anchor_match_count === 1) {
          if (localMatches.length === 0) staleWhy = '原绑定锚点已消失';
          else if (localMatches.length > 1) staleWhy = '原绑定锚点定位不再唯一（存在歧义）';
          else if (localMatches[0].text !== decision.anchor_line || localMatches[0].paragraph_sha256 !== decision.anchor_paragraph_sha256) {
            staleWhy = '原绑定同段正文已在裁定后被改写';
          }
        } else if (decision.evaluated_story_sha256 && hash(current[STORY]) !== decision.evaluated_story_sha256) {
          staleWhy = '原无唯一锚点绑定且现稿已变化';
        }
        if (staleWhy) {
          pending = true;
          effectiveConflict = staleWhy;
          needsDecision = true;
          issues.push(`意见 ${index} 原 ${decision.outcome} 决定失效（${staleWhy}），不能沿用旧确认，请按现稿重新 feedback`);
        }
      }
      if (!pending && needsDecision) {
        try {
          const actual=decisionSource(paths,change,decision.authority);
          if (actual.authority_sha256!==decision.authority_sha256 || actual.authority_path!==decision.authority_path)
            throw new Error('裁定依据已变 '+decision.authority);
        } catch (error) {
          pending=true;
          issues.push('意见 '+index+' '+error.message+'，请按现有原件重新 feedback');
        }
      }
    }
    return {...row,index,route:needsDecision?'original_request':'author',conflict:effectiveConflict,
      decision:decision ?? null,pending};
  });
  const priorClosed = listUpdateRecords(paths)
    .filter(r => r.status === 'closed' && r.update_id !== change.update_id)
    .sort((a, b) => String(a.closed_at ?? '').localeCompare(String(b.closed_at ?? '')) || a.update_id.localeCompare(b.update_id))
    .at(-1) ?? null;
  const comparison = compareUpdateBaseline(paths, {
    lastClosedRecord: priorClosed?.record ?? null,
    currentRecord: change,
    storyExists: Boolean(current[STORY]),
    storyText: current[STORY] ? textOf(current[STORY]) : '',
  });
  const links = textOf(current[STORY]).split(/\r?\n/).flatMap((line,i)=>
    /^#{2,4} |!\[|^\||^(?:~~~|```)mermaid/.test(line) ? [{line:i+1,text:line}] : []);
  return {feature:change.feature,update_id:change.update_id,request:input.request,
    status:change.status ?? 'open',before:hashes(before),current:hashes(current),ownedAfter:hashes(ownedAfter),
    reviewed:hash(reviewed),sources,opinions,issues,targets:input.targets,inspect:links,
    comparison,
    ...(change.preservedExternal ? { preservedExternal: change.preservedExternal } : {}),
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
  const currentStory = snapshot(target(paths, STORY));
  const localMatches = currentStory ? locateAnchor(textOf(currentStory), row.anchor) : [];
  const hasExternalBase = Boolean(record.input.base || row.external);
  const baseEntry = record.reviewed ?? (!hasExternalBase ? record.before[STORY] : null);
  const decision = {
    index,
    outcome,
    reason,
    conflict: row.conflict,
    evaluated_base_sha256: hash(baseEntry),
    evaluated_story_sha256: hash(currentStory),
    anchor_match_count: localMatches.length,
    anchor_line: localMatches.length === 1 ? localMatches[0].text : null,
    anchor_paragraph_sha256: localMatches.length === 1 ? localMatches[0].paragraph_sha256 : null,
    anchor_section: localMatches.length === 1 ? localMatches[0].section : null,
    condition: { kind: row.kind, route: row.route, had_conflict: Boolean(row.conflict) },
  };
  if (outcome!=='pending' && row.route==='original_request')
    Object.assign(decision,{authority},decisionSource(paths,record,authority));
  record.decisions[index]=decision;
  record.pending=[];
  atomicWriteJson(file,record);
  return updatePrepare(paths,record);
}

// 在业务完成时取本次能确认的事实。锁超时或坏账不得把版本采集推迟到补记时。
function completedBy(root,actor) {
  const text=value=>typeof value==='string' && value.trim() || null;
  const gaps=[];
  const version=(file,name)=>{
    try {
      const raw=fs.readFileSync(file,'utf8');
      const parsed=String(file).endsWith('.json') ? JSON.parse(raw) : parseYaml(raw,{projectRoot:root});
      const value=text(parsed?.version);
      if (!value) gaps.push(name+' 缺版本');
      return value;
    } catch (error) {
      gaps.push(name+' 版本未取得 '+error.message);
      return null;
    }
  };
  return {agent:text(actor?.agent),model:text(actor?.model),
    ext:version(new URL('../../../../../manifest.yaml',import.meta.url),'Extension'),
    fw:version(path.join(root,'framework/package.json'),'Framework'),gaps};
}

export function updateClose(paths,id,results) {
  const {file,record} = updateRecord(paths,id);
  const prep = updatePrepare(paths,record);
  if (prep.status==='restored') throw new Error('本轮已撤回');
  if (prep.status==='closed') return prep;
  const pending = [...prep.issues,...prep.opinions.filter(r=>r.pending).map(r=>'意见 '+r.index+' 未决')];
  for (const rel of prep.targets) {
    const item = snapshot(target(paths,rel));
    const result = results?.[rel];
    if (Object.hasOwn(record.ownedAfter,rel)) {
      const ownedHash = hash(record.ownedAfter[rel]);
      const currentHash = hash(item);
      if (currentHash!==ownedHash) {
        pending.push(rel+' 已确认写后像与现场分叉（已确认 '+(ownedHash ?? '已删除')+'，现场 '+(currentHash ?? '已删除')+'），保留原归属与现场待核');
      } else if (result && result.sha256!==undefined && result.sha256!==ownedHash) {
        pending.push(rel+' 传入摘要与已确认写后像不符');
      }
      continue;
    }
    if (result && result.sha256===hash(item) && (item?.bytes || (rel!==STORY && result.deleted===true))) {
      if (hash(record.before[rel])===hash(item)) {
        if (!result.kept?.trim()) pending.push(rel+' 未变，请说明保留依据');
      } else if (result.kept?.trim()) {
        // 本轮声明保留原样但文件发生异段/外部人改：保护外部人改，绝不认领进 ownedAfter
        record.preservedExternal ??= {};
        record.preservedExternal[rel] = {
          before_sha256: hash(record.before[rel]),
          observed_sha256: hash(item),
          kept: result.kept.trim(),
        };
      } else if (rel === STORY && prep.opinions.length > 0
        && prep.opinions.every(o => o.decision && (o.decision.outcome === 'retained' || o.decision.outcome === 'equivalent'))) {
        pending.push(rel+' 本轮无已采纳改稿意见却发生变化，传入现件摘要不能代替写后归属；如为异段人改请带 kept 说明保留且不认领该改动，或核清来源后再关闭');
      } else {
        record.ownedAfter[rel]=item;
      }
    } else {
      pending.push(rel+' 缺本轮写后实物或摘要不符');
    }
  }
  for (const row of prep.opinions.filter(r=>r.decision?.outcome==='accepted')) {
    for (const rel of row.targets ?? [STORY]) {
      if (!Object.hasOwn(record.ownedAfter,rel)) pending.push('已采纳意见 '+row.index+' 尚无对应实物 '+rel);
    }
  }
  if (!pending.length) {
    try {
      const storyText = fs.readFileSync(paths.storyPath,'utf8');
      figureAssets(paths.featureRoot, storyText);
      const figCheck = validateDraftFigureSources(paths.featureRoot, storyText);
      if (!figCheck.ok) pending.push(...figCheck.problems);
    } catch (error) { pending.push(error.message); }
  }
  // 原已引用资产发生未纳入本轮写集的变化时，不能关成可撤回，先列出真实冲突并保留前像与人改
  const targetSet = new Set(prep.targets);
  for (const asset of record.originalAssets ?? []) {
    if (!asset?.path || targetSet.has(asset.path)) continue;
    try {
      const cur = snapshot(resolveAuthorizedPath(paths.root, [paths.featureRoot], path.resolve(paths.featureRoot, asset.path)));
      if (!cur || cur.sha256 !== asset.sha256) {
        pending.push(`原已引用资产 ${asset.path} 在本轮写集之外发生变化（写前 ${String(asset.sha256).slice(0, 12)}，现件 ${cur?.sha256 ? cur.sha256.slice(0, 12) : '缺失'}），保留前像与人改，不能关成可撤回`);
      }
    } catch (error) {
      pending.push(`原已引用资产 ${asset.path} 不可核实（${error.message}）`);
    }
  }
  record.pending=pending;
  if (!pending.length) {
    record.status='closed';
    record.closed_at=new Date().toISOString();
    record.completed_by=completedBy(paths.root,record.input.actor);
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

// 跳过围栏内的标题与空行分段，保留原始换行，每段作为一次合并单位。只采用无冲突的结果，不写冲突标记。
function splitStoryParagraphs(text) {
  const rawLines = text.match(/[^\n]*\n|[^\n]+$/g) ?? [];
  const plainLines = rawLines.map(line => line.replace(/\r?\n$/, ''));
  const fenced = new Set();
  for (const f of fenceRanges(plainLines)) {
    for (let i = f.from; i <= f.to; i++) fenced.add(i);
  }
  const parts = [];
  let buf = '';
  const flush = () => { if (buf) { parts.push(buf); buf = ''; } };
  for (let i = 0; i < rawLines.length; i++) {
    const raw = rawLines[i];
    const plain = plainLines[i];
    if (fenced.has(i)) { buf += raw; continue; }
    if (/^[ \t]*$/.test(plain)) { flush(); parts.push(raw); continue; }
    if (/^#{1,6} /.test(plain)) flush();
    buf += raw;
  }
  flush();
  return parts;
}

function ordinaryLinkReferences(story) {
  const lines = String(story ?? '').split(/\r?\n/);
  const fenced = new Set();
  for (const f of fenceRanges(lines)) {
    for (let i = f.from; i <= f.to; i++) fenced.add(i);
  }
  const refs = [];
  lines.forEach((line, i) => {
    if (fenced.has(i)) return;
    for (const link of markdownLinks(line).links) {
      if (link.image || /^(?:https?:|mailto:|data:|#)/i.test(link.target)) continue;
      let decoded = null;
      try { decoded = decodeURIComponent(link.target.split(/[?#]/)[0]); } catch { continue; }
      if (!decoded || path.isAbsolute(decoded)) continue;
      const rel = path.posix.normalize('AR/' + decoded.replace(/\\/g, '/'));
      if (!rel || rel === 'AR' || rel.startsWith('..') || rel === STORY) continue;
      refs.push({ id: rel, path: rel });
    }
  });
  return refs;
}

function retainedStory(before,owned,current,temp) {
  if (!current) throw new Error('现场正文不存在，先核对后续删除');
  if (!owned || hash(before)===hash(current)) return verifiedBytes(current,STORY);
  if (hash(owned)===hash(current)) return verifiedBytes(before,STORY);
  const files = [current,owned,before].map((entry,i)=>{
    const file = path.join(temp,String(i));
    const parts = splitStoryParagraphs(verifiedBytes(entry,STORY).toString('utf8'));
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
  const current = capture(paths,Object.keys(before));
  // 逐件比较 before、可证 ownedAfter 与现件：未触碰件不挡其他项；任一已变目标缺少可证 ownedAfter 时一律阻断，不能标整轮已撤回
  const perFile = Object.keys(before).map(rel => {
    const bSha = hash(before[rel]);
    const oSha = Object.hasOwn(ownedAfter, rel) ? hash(ownedAfter[rel]) : null;
    const cSha = hash(current[rel]);
    let ownership;
    if (bSha === cSha) ownership = 'unchanged';
    else if (!Object.hasOwn(ownedAfter, rel)) ownership = 'unknown_unowned';
    else if (cSha === oSha) ownership = 'owned_match';
    else ownership = 'owned_human_edited';
    return { path: rel, before_sha256: bSha, owned_after_sha256: oSha, current_sha256: cSha, ownership };
  });
  const unownedChanged = perFile.filter(f => f.ownership === 'unknown_unowned');
  if (!Object.keys(ownedAfter).length || unownedChanged.length > 0) {
    const reason = !Object.keys(ownedAfter).length ? 'no_confirmed_after_snapshot' : 'partial_unowned_changes';
    return {
      ...updatePrepare(paths, record),
      ok: false,
      status: 'restore_blocked',
      reason,
      message: unownedChanged.length
        ? `存在缺少已核写后归属的现场变化（${unownedChanged.map(f => f.path).join('、')}），保留现场且不得标整轮已撤回；请逐件核对后决定保留或手工回退`
        : '本轮仅有写前快照而无已核实的写后归属，保留现场且不自动覆盖未知差异；请先逐件核对后决定保留或手工回退',
      files: perFile,
    };
  }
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
    // 原图按写前字节暂存。仍有人工引用的图则用现场解析，不能先把共享依赖换成旧版。
    const existing = rel => snapshot(resolveAuthorizedPath(paths.root,[paths.featureRoot],path.resolve(paths.featureRoot,rel)));
    for (const [rel,owned] of Object.entries(ownedAfter)) {
      if (rel===STORY) continue;
      target(paths,rel);
      if (!Object.hasOwn(before,rel)) throw new Error('缺少写前快照 '+rel);
      if (hash(current[rel])===hash(before[rel])) continue;
      if (hash(current[rel])!==hash(owned)) throw new Error('后续人改与撤回争用 '+rel);
      planned.set(rel,verifiedBytes(before[rel],rel));
    }
    for (const {path:rel,sha256} of originalAssets) {
      const bytes=planned.has(rel) ? planned.get(rel) : verifiedBytes(existing(rel),rel);
      if (!bytes || sha256Hex(bytes)!==sha256) throw new Error('原图或依赖缺少同版备份 '+rel);
      stage(rel,bytes);
    }
    const oldRefs=figureReferences(textOf(before[STORY]));
    const wanted=new Map();
    for (const ref of figureReferences(retained)) {
      const match=oldRefs.findIndex(old=>old.path===ref.path && old.id===ref.id);
      if (match>=0) oldRefs.splice(match,1);
      const from=match<0 ? paths.featureRoot : mirror;
      for (const asset of figureFiles(from,ref)) {
        const prior=wanted.get(asset.path);
        if (prior && prior.sha256!==asset.sha256)
          throw new Error('图版本冲突 '+prior.owner+' 与 '+ref.path+' 需要不同版本的 '+asset.path+'，请分开引用后再撤回');
        wanted.set(asset.path,{owner:ref.path,sha256:asset.sha256,retain:match<0 || prior?.retain});
      }
    }
    const oldLinks=ordinaryLinkReferences(textOf(before[STORY]));
    for (const ref of ordinaryLinkReferences(retained)) {
      const match=oldLinks.findIndex(old=>old.path===ref.path);
      if (match>=0) oldLinks.splice(match,1);
      const from=match<0 ? paths.featureRoot : (fs.existsSync(path.resolve(mirror,ref.path)) ? mirror : paths.featureRoot);
      const filePath=path.resolve(from,ref.path);
      if (!fs.existsSync(filePath) || !fs.statSync(filePath).isFile()) continue;
      const assets=/\.svg$/i.test(ref.path)
        ? figureFiles(from,ref)
        : [{id:ref.id,path:ref.path,sha256:sha256Hex(fs.readFileSync(filePath))}];
      for (const asset of assets) {
        const prior=wanted.get(asset.path);
        if (prior && prior.sha256!==asset.sha256)
          throw new Error('图版本冲突 '+prior.owner+' 与 '+ref.path+' 需要不同版本的 '+asset.path+'，请分开引用后再撤回');
        wanted.set(asset.path,{owner:ref.path,sha256:asset.sha256,retain:match<0 || prior?.retain});
      }
    }
    for (const [rel,need] of wanted) {
      if (!need.retain) continue;
      const bytes=verifiedBytes(existing(rel),rel);
      if (!bytes || sha256Hex(bytes)!==need.sha256) throw new Error('人改图或依赖在比较期间变化 '+rel);
      stage(rel,bytes);
      if (planned.delete(rel)) keep.add(rel);
    }
    const required=figureAssets(mirror,retained);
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
