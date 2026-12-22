/**
 * 正式图与同图增强 SVG 视图 + 材料图片身份与落点核对。
 */
import * as fs from 'node:fs';
import * as path from 'node:path';
import { spawnSync } from 'node:child_process';
import { createHash } from 'node:crypto';
import { fileURLToPath } from 'node:url';
import {
  fenceRanges, FIGURE_MARK, markPairs,
} from './story-doc.mjs';
import { imageLinks } from '../../../../hooks/shared/markdown-links.mjs';
import { resolveAuthorizedPath } from '../../../../hooks/shared/paths.mjs';

function runPython(script, args = []) {
  for (const py of (process.platform === 'win32' ? ['python', 'python3'] : ['python3', 'python'])) {
    const r = spawnSync(py, ['-B', script, ...args], { encoding: 'utf8', maxBuffer: 16 * 1024 * 1024 });
    if (r.error?.code === 'ENOENT') continue;
    return r.error ? { error: r.error.message, stdout: '', output: '' } : { status: r.status, stdout: r.stdout ?? '', output: (r.stderr || r.stdout || '').trim(), ...(r.status ? { error: (r.stderr || r.stdout || `exit ${r.status}`).trim() } : {}) };
  }
  return { error: '找不到 python/python3 可执行文件', stdout: '', output: '' };
}

const DOCX_SVG = path.join(path.dirname(fileURLToPath(import.meta.url)), 'docx-svg.py');
const shaHex = bytes => createHash('sha256').update(bytes).digest('hex');
const readOr = (file) => { try { return fs.readFileSync(file, 'utf-8'); } catch { return null; } };
const lf = text => (text === null ? null : text.replace(/\r\n/g, '\n'));
const srcPath = (featureRoot, id) => path.join(featureRoot, 'AR', 'story-src', 'figures', `${id}.mmd`);
const canonicalSvgRel = id => `AR/figures/publish/${id}.svg`;
const legacySvgRel = id => `AR/figures/${id}.svg`;
const refLine = (id, ref = `figures/publish/${id}.svg`, alt = id) => `![${alt || id}](${ref})`;
function beginMarker(id, alt) {
  const clean = String(alt ?? '').replace(/["\r\n]/g, ' ').replace(/-->/g, '—>').trim();
  return clean && clean !== id
    ? `<!-- story-figure:${id}:begin alt="${clean}" -->`
    : `<!-- story-figure:${id}:begin -->`;
}

function resolveSvgLocation(featureRoot, id) {
  const pubRel = canonicalSvgRel(id), legRel = legacySvgRel(id);
  const pubAbs = path.join(featureRoot, ...pubRel.split('/'));
  const legAbs = path.join(featureRoot, ...legRel.split('/'));
  const hasPub = fs.existsSync(pubAbs), hasLeg = fs.existsSync(legAbs);
  if (hasPub && hasLeg) {
    try {
      if (!fs.readFileSync(pubAbs).equals(fs.readFileSync(legAbs))) {
        return {
          rel: pubRel, ref: `figures/publish/${id}.svg`, abs: pubAbs, exists: true, legacy: false,
          conflict: `同时存在新版 ${pubRel} 与旧版 ${legRel} 且内容不同：请保留确认版本后重试`,
        };
      }
    } catch {}
  }
  if (hasPub) return { rel: pubRel, ref: `figures/publish/${id}.svg`, abs: pubAbs, exists: true, legacy: false, conflict: null };
  if (hasLeg) return { rel: legRel, ref: `figures/${id}.svg`, abs: legAbs, exists: true, legacy: true, conflict: null };
  return { rel: pubRel, ref: `figures/publish/${id}.svg`, abs: pubAbs, exists: false, legacy: false, conflict: null };
}

const enhanced = (featureRoot, id, extraIds = null) => resolveSvgLocation(featureRoot, id).exists
  || Boolean(extraIds?.has?.(id));
const mermaidBody = src => ['```mermaid', ...src.replace(/\r?\n$/, '').split(/\r?\n/), '```'];
function svgFacts(featureRoot, id, file = resolveSvgLocation(featureRoot, id).abs) {
  if (!fs.existsSync(file)) return { missing: true };
  const result = runPython(DOCX_SVG, ['--check-svg', file, ...id ? ['--id', id] : [], '--json']);
  try {
    const facts = JSON.parse(result.stdout);
    if (Array.isArray(facts?.problems)) return facts;
  } catch { /* 使用转换器的实际诊断 */ }
  return { error: result.error || result.output || '图依赖不可读' };
}

const ID_RE = /^[A-Za-z0-9][\w-]*$/;
const OLD_SLOT = /^<!-- story-reading:[A-Za-z0-9][\w-]*:(begin|end) -->$/;
const rowsOf = x => Array.from({ length: x.to - x.from + 1 }, (_, k) => x.from + k);

function parseFigureImageLine(line, blockId) {
  const trimmed = String(line ?? '').trim();
  const m = /^!\[([^\]]*)\]\(\s*([^)\s]+)\s*\)$/.exec(trimmed);
  if (!m) return null;
  const alt = m[1];
  const target = m[2].replace(/\\/g, '/');
  if (target === `figures/publish/${blockId}.svg` || target === `figures/${blockId}.svg`) {
    return { alt, target };
  }
  return null;
}

function formOf(block) {
  const b = block.body;
  const fences = fenceRanges(b);
  if (b[0] === '```mermaid' && b[b.length - 1] === '```' && fences.length === 1
      && fences[0].closed && fences[0].from === 0 && fences[0].to === b.length - 1) return 'mermaid';
  if (b.length === 1 && parseFigureImageLine(b[0], block.id)) return 'svg';
  return null;
}

function normalizeStoryTarget(featureRoot, storyRel = 'AR/story.md') {
  const clean = String(storyRel ?? 'AR/story.md').replace(/\\/g, '/').trim() || 'AR/story.md';
  if (clean === 'AR/story.md') return clean;
  if (!/^AR\/story-src\/updates\/[A-Za-z0-9._-]+\/candidates\/[^/\\]+\.md$/.test(clean)) {
    throw new Error(`view --candidate 仅允许指向本轮授权候选正文（AR/story-src/updates/<id>/candidates/*.md）：${clean}`);
  }
  const abs = resolveAuthorizedPath(featureRoot, [featureRoot], path.resolve(featureRoot, clean));
  const expected = path.relative(fs.realpathSync(featureRoot), abs).split(path.sep).join('/');
  if (expected !== clean) throw new Error(`拒绝通过链接访问候选正文：${clean}`);
  return clean;
}

function inspect(featureRoot, rawOverride = undefined, storyRel = 'AR/story.md') {
  const targetRel = normalizeStoryTarget(featureRoot, storyRel);
  const raw = rawOverride !== undefined ? rawOverride : readOr(path.join(featureRoot, ...targetRel.split('/')));
  if (raw === null) return { raw };
  const lines = raw.split(/\r?\n/);
  const { spans: blocks, problems } = markPairs(lines, FIGURE_MARK, '图块');
  const fenced = new Set(fenceRanges(lines).flatMap(rowsOf));
  const old = lines.findIndex((l, i) => !fenced.has(i) && OLD_SLOT.test(l.trim()));
  if (old >= 0) {
    problems.push(`第 ${old + 1} 行存在不受支持的补充阅读槽标记：当前仅支持同号图块（story-figure），请先在原版本收口或移除后再继续`);
  }
  for (const b of blocks) {
    b.form = formOf(b);
    b.imgMeta = b.form === 'svg' ? parseFigureImageLine(b.body[0], b.id) : null;
    b.alt = b.imgMeta?.alt || b.markAlt || b.id;
    b.src = lf(readOr(srcPath(featureRoot, b.id)));
    b.drift = b.form==='mermaid' && b.src!==null && mermaidBody(b.src).join('\n')!==b.body.join('\n');
    const at = `图块 ${b.id}（第 ${b.from + 1}–${b.to + 1} 行）`;
    b.problem = b.src === null ? `${at} 的源 AR/story-src/figures/${b.id}.mmd 不在：从备份或真实依据恢复源`
      : b.form ? null : `${at} 里不是一个 Mermaid 围栏，也不是指向 figures/publish/${b.id}.svg（或 figures/${b.id}.svg）的单行图片引用`;
  }
  return { raw, lines, blocks, problems };
}

const SOURCE_BINDING_RE = /<!--\s*story-figure-source-sha256:([0-9a-f]{64})\s*-->/i;

function readSvgSourceBinding(absFile) {
  const raw = readOr(absFile);
  if (raw === null) return null;
  const m = SOURCE_BINDING_RE.exec(raw);
  return m ? m[1].toLowerCase() : null;
}

/** 显示视图不改变业务图的结构。只在内存还原同一块，仍要核实实际展示的 SVG。 */
export function structureSource(featureRoot,story) {
  const {blocks,lines,problems} = inspect(featureRoot,story);
  for (const b of blocks.reverse()) {
    if (b.problem) { problems.push(b.problem); continue; }
    if (b.form!=='svg') continue;
    const gap = svgGap(featureRoot,b.id,b.src);
    if (gap) problems.push(gap.reason);
    lines.splice(b.from+1,b.to-b.from-1,...mermaidBody(b.src));
  }
  return {text:lines.join('\n'),problems};
}

function diagrams(lines,blocks) {
  const used=new Set(blocks.map(b=>b.id.toLowerCase()));
  return fenceRanges(lines).filter(f=>f.lang==='mermaid' && f.closed).map(f=>{
    const source=lines.slice(f.from+1,f.to).join('\n');
    const block=blocks.find(b=>b.from<f.from && f.to<b.to);
    const base='fig-'+shaHex(source).slice(0,8);
    let id=block?.id ?? base;
    if (!block) {
      for (let n=2;used.has(id);n++) id=base+'-'+n;
      used.add(id);
    }
    return {id,source,from:f.from,to:f.to,prepared:!!block};
  });
}

export function formalFigures(storyText) {
  const lines=String(storyText ?? '').split(/\r?\n/);
  return diagrams(lines,markPairs(lines,FIGURE_MARK,'图块').spans)
    .map(({id,source,from,prepared})=>({id,source,line:from+1,prepared}));
}

function svgGap(featureRoot, id, expectedMmd = null) {
  const loc = resolveSvgLocation(featureRoot, id);
  if (loc.conflict) return { state: 'svg-invalid', reason: loc.conflict };
  const facts = svgFacts(featureRoot, id, loc.abs);
  if (facts.missing) return { state: 'no-svg', reason: `还没有增强阅读图 ${loc.rel}：按 reference/svg.md 依 ${id}.mmd 制作` };
  if (facts.error || facts.problems.length) {
    return {
      state: 'svg-invalid',
      reason: facts.error ? `结构检查跑不起来（${facts.error}）` : `结构检查没过：${facts.problems.join('；')}`,
    };
  }
  const boundSha = readSvgSourceBinding(loc.abs);
  if (expectedMmd !== null) {
    const currentSha = shaHex(Buffer.from(lf(expectedMmd), 'utf8'));
    if (!boundSha) {
      return {
        state: 'svg-unbound',
        reason: `现有增强图 ${loc.rel} 缺少与当前图源 ${id}.mmd（${currentSha.slice(0, 12)}）的同版绑定摘要，保留旧图供对照但不能自动切换；请通过 story-tool.mjs 重新生成带同版源绑定的显示件后再切换`,
      };
    }
    if (boundSha !== currentSha) {
      return {
        state: 'svg-stale',
        reason: `图源 ${id}.mmd 已变化（当前 ${currentSha.slice(0, 12)}，现有 ${loc.rel} 绑定旧源 ${boundSha.slice(0, 12)}），保留旧图供对照，请重新制作同版显示件后再切换`,
      };
    }
  }
  return null;
}

// 先保留已分配的图号，再按正文顺序为普通围栏分配。查询和实际动作使用同一现场。
function viewPlan(featureRoot,raw,extraIds,storyRel='AR/story.md') {
  const v=inspect(featureRoot,raw,storyRel);
  if (v.raw===null) return {...v,blocks:[],problems:[]};
  const plain=diagrams(v.lines,v.blocks).filter(f=>!f.prepared)
    .map(f=>({...f,form:'mermaid',src:lf(readOr(srcPath(featureRoot,f.id)))}));
  v.blocks=[...v.blocks.map(b=>({...b,prepared:true})),...plain].sort((a,b)=>a.from-b.from);
  for (const b of v.blocks) {
    const {id,prepared,form}=b;
    const svgLoc=resolveSvgLocation(featureRoot,id);
    const paths={story:'AR/story.md',source:'AR/story-src/figures/'+id+'.mmd',svg:svgLoc.rel};
    const hasSvg=svgLoc.exists || Boolean(extraIds?.has?.(id));
    let state, reason;
    if (!prepared) {
      const occupied=fs.existsSync(srcPath(featureRoot,id)) || hasSvg;
      if (occupied && b.src!==b.source+'\n') {
        state='source-conflict';
        reason='预定图号已有其他图源或孤立显示件，先核对原件，保留现场';
      } else {
        state='inline';
        reason='内嵌图可直接阅读。获准增强才按 paths 留写前快照，再 prepare --id '+id;
      }
    } else if (b.problem) {
      state='blocked';
      reason=b.problem;
    } else if (b.drift) {
      const storySource = b.body.slice(1, -1).join('\n') + '\n';
      const mirrorSource = b.src ?? '';
      state = 'source-drift';
      reason = '正文与镜像不同，保留双方。先核双方差异与人改，再用 --sync story 或 --sync mirror 明确同步方向并重核显示件';
      b.driftDiff = {
        story_sha256: shaHex(Buffer.from(storySource, 'utf8')),
        mirror_sha256: shaHex(Buffer.from(mirrorSource, 'utf8')),
        story_source: storySource,
        mirror_source: mirrorSource,
      };
    } else if (form!=='svg' && !hasSvg) {
      state='no-svg';
      reason='镜像已同步，未制作增强图。可继续使用内嵌图';
    } else {
      const gap=svgGap(featureRoot,id,b.src);
      state=gap?.state ?? 'ready';
      reason=gap?.reason ?? '仅结构可切换，图义与实际显示效果待人核对';
    }
    b.info={id,line:b.from+1,form,prepared,paths,state,reason,display_ready:state==='ready',...(b.driftDiff ? {drift_diff:b.driftDiff} : {})};
  }
  return v;
}

export function readingWork(featureRoot,rawOverride=undefined,{extraFigureIds=null,storyRel='AR/story.md'}={}) {
  const {blocks,problems}=viewPlan(featureRoot,rawOverride,extraFigureIds,storyRel);
  const figures=blocks.map(b=>b.info);
  const items=figures.filter(f=>f.state!=='inline' && !(f.state==='no-svg' && f.form==='mermaid'))
    .map(({id,line,form,state,reason,display_ready})=>({id,line,form,state,reason,display_ready,display_state:state}));
  const gaps=[...problems,...items.filter(i=>!i.display_ready).map(i=>i.id+'：'+i.reason)];
  return {applicable:!!(figures.length || problems.length),complete:!gaps.length,items,figures,
    active_svg_ids:figures.filter(f=>f.form==='svg').map(f=>f.id),problems,
    next:gaps.length ? gaps.join('。') : null};
}

export function switchView(featureRoot,mode,{id='',figureEligibility=null,recoverFromMirror=false,syncFrom=null,expectedStorySha=null,expectedMirrorSha=null,storyRel='AR/story.md'}={}) {
  const out={changed:false,problems:[],notes:[],kept:[],counts:{mermaid:0,svg:0},writes:[]};
  if (!['prepare','mermaid','svg','toggle'].includes(mode)) throw new Error('未知显示方式 '+mode);
  if (syncFrom && !['story', 'mirror'].includes(syncFrom)) throw new Error('无效同步方向 ' + syncFrom + '（仅支持 story 或 mirror）');
  const targetRel = normalizeStoryTarget(featureRoot, storyRel);
  const v=viewPlan(featureRoot,undefined,null,targetRel);
  if (v.raw===null) {
    if (mode!=='mermaid') out.problems.push(`${targetRel} 不在`);
    return out;
  }
  const selected=v.blocks.filter(b=>!id || b.id===id);
  if (id && (!ID_RE.test(id) || !selected.length)) out.problems.push('无法定位图 '+id+'，请重新查 status 核对现稿');
  out.problems.push(...v.problems);
  if (out.problems.length) return out;
  if (!selected.length) return {...out,notes:['正文没有正式图']};
  if (mode==='toggle') mode=selected.some(b=>b.form==='svg') ? 'mermaid' : 'svg';

  // 仅替换所选区间。每行保留原终止符，混合换行和末行不补写。
  const chunks=v.raw.split(/(?<=\n)/);
  const writes=[];
  function edit(b,rows,whole=false) {
    const first=whole?b.from:b.from+1, last=whole?b.to:b.to-1;
    const eol=chunks[b.from].endsWith('\r\n')?'\r\n':'\n';
    const end=chunks[last]?.match(/\r?\n$/)?.[0] ?? (last<first?eol:'');
    chunks.splice(first,last-first+1,rows.join(eol)+end);
  }
  for (const b of [...selected].reverse()) {
    const info=b.info;
    // 普通 prepare 只准备，不擅自拿旧镜像覆盖写坏的正文块；仅在显式恢复许可（recoverFromMirror）下重建
    const recover=mode==='prepare' && Boolean(recoverFromMirror) && id && b.problem && b.src!==null;
    if (info.state==='source-conflict' || (b.problem && !recover) || (info.state==='source-drift' && mode!=='prepare')) {
      out.problems.push(b.id+'：'+info.reason);
      continue;
    }
    if (mode==='prepare') {
      if (recover) {
        edit(b,mermaidBody(b.src));
        out.notes.push(b.id+' 已从镜像恢复，须核对实际图义');
      } else if (!b.prepared) {
        edit(b,['<!-- story-figure:'+b.id+':begin -->','',...mermaidBody(b.source+'\n'),'','<!-- story-figure:'+b.id+':end -->'],true);
        if (b.src===null) writes.push([info.paths.source,b.source+'\n']);
      } else if (info.state==='source-drift') {
        if (!syncFrom) {
          out.drift_details = [...(out.drift_details ?? []), { id: b.id, write_set: [info.paths.story, info.paths.source], ...b.driftDiff }];
          out.problems.push(`${b.id}：正文与镜像存在差异（正文 ${b.driftDiff.story_sha256.slice(0, 12)}，镜像 ${b.driftDiff.mirror_sha256.slice(0, 12)}），普通 prepare 不覆盖人改；请核对双方后以 --sync story 或 --sync mirror 明确选择同步方向`);
          continue;
        }
        if (expectedStorySha && expectedStorySha !== b.driftDiff.story_sha256) {
          out.problems.push(`${b.id}：正文图源在同步前已再次变化（期望 ${expectedStorySha.slice(0, 12)}，当前 ${b.driftDiff.story_sha256.slice(0, 12)}），保留双方未覆盖`);
          continue;
        }
        if (expectedMirrorSha && expectedMirrorSha !== b.driftDiff.mirror_sha256) {
          out.problems.push(`${b.id}：镜像图源在同步前已再次变化（期望 ${expectedMirrorSha.slice(0, 12)}，当前 ${b.driftDiff.mirror_sha256.slice(0, 12)}），保留双方未覆盖`);
          continue;
        }
        if (syncFrom === 'story') {
          writes.push([info.paths.source, b.driftDiff.story_source]);
        } else {
          edit(b, ['', ...mermaidBody(b.driftDiff.mirror_source), '']);
        }
      }
      out.notes.push(b.id+' 的镜像不证明原 SVG 仍适用，切换前核对同版图义和画面');
    } else if (mode==='mermaid') {
      if (b.form==='svg') {
        if (b.alt && b.alt !== b.id) {
          edit(b, [beginMarker(b.id, b.alt), '', ...mermaidBody(b.src), '', `<!-- story-figure:${b.id}:end -->`], true);
        } else {
          edit(b, ['', ...mermaidBody(b.src), '']);
        }
      }
    } else {
      const gap=!info.display_ready ? info : figureEligibility?.(b.id);
      if (gap) {
        // 请求 SVG 但当前缺同版依据时：保留已有正文块与原 SVG 不动，只报告缺口原因，绝不改写成 Mermaid 后宣称 kept
        out.kept.push({id:b.id,reason:gap.reason});
      } else if (b.form!=='svg') {
        const svgLoc = resolveSvgLocation(featureRoot, b.id);
        const line = refLine(b.id, svgLoc.ref, b.alt || b.id);
        if (b.markAlt !== undefined) {
          edit(b, [`<!-- story-figure:${b.id}:begin -->`, '', line, '', `<!-- story-figure:${b.id}:end -->`], true);
        } else {
          edit(b, ['', line, '']);
        }
      }
    }
  }
  if (out.problems.length) return {...out,notes:[]};
  const after=chunks.join('');
  if (after!==v.raw) writes.push([targetRel,after]);
  for (const [rel,text] of writes) {
    const file=path.join(featureRoot,rel);
    if (path.relative(fs.realpathSync(featureRoot),resolveAuthorizedPath(featureRoot,[featureRoot],file)).split(path.sep).join('/')!==rel)
      throw new Error('拒绝通过链接覆盖 '+rel);
    const before=fs.existsSync(file)?fs.readFileSync(file):null;
    if (rel===targetRel && before?.toString('utf8')!==v.raw)
      throw new Error('正文在准备期间已变，请保留现场并重新查询');
    if (rel!==targetRel) {
      const selectedSource=selected.find(b=>b.info.paths.source===rel);
      if ((before && !selectedSource.prepared) || lf(before?.toString('utf8') ?? null)!==selectedSource.src)
        throw new Error('图源在准备期间已变，请重新核对 '+rel);
    }
    const bytes=Buffer.from(text,'utf8');
    if (before?.equals(bytes)) continue;
    fs.mkdirSync(path.dirname(file),{recursive:true});
    fs.writeFileSync(file,bytes,{flag:before?'w':'wx'});
    out.writes.push({rel,beforeSha:before?shaHex(before):null,afterBytes:bytes});
  }
  out.changed=!!out.writes.length;
  const lines=after.split(/\r?\n/);
  out.counts.mermaid=fenceRanges(lines).filter(f=>f.closed && f.lang==='mermaid').length;
  out.counts.svg=markPairs(lines,FIGURE_MARK,'图块').spans.filter(b=>formOf(b)==='svg').length;
  return out;
}

export function imagesIn(manifest) {
  const fix = '——这份清单由 `story-cli import` 生成';
  if (manifest === null || typeof manifest !== 'object') return { images: [], gap: `AR/story-src/materials.json：读不出材料清单${fix}` };
  if (manifest.invalidSchema || (manifest.schema !== undefined && manifest.schema !== 1)) {
    return { images: [], gap: `AR/story-src/materials.json：仅支持 schema 1（当前 ${manifest.schema ?? '缺失'}）${fix}` };
  }
  if (manifest.schema === 1 && Array.isArray(manifest.items)) {
    const bySha = new Map();
    for (const it of manifest.items) {
      if (it.kind === 'answer') continue;
      for (const a of it.assets ?? []) {
        if (!bySha.has(a.sha256)) bySha.set(a.sha256, new Set());
        bySha.get(a.sha256).add(a.path);
      }
    }
    return { images: [...bySha.entries()].map(([sha, ps]) => ({ kind: 'image', sha256: sha, paths: [...ps].sort() })), gap: null };
  }
  return { images: [], gap: `AR/story-src/materials.json：没有合法 \`items\` 数组${fix}` };
}

/** 保留每个引用者，重复的实际路径可能同时被原稿和人改使用。 */
export function figureReferences(story) {
  const lines = story.split(/\r?\n/);
  const {spans,problems} = markPairs(lines,FIGURE_MARK,'图块');
  const skip = new Set(fenceRanges(lines).flatMap(rowsOf));
  const refs = [];
  for (const block of spans) {
    const {id} = block, form = formOf(block);
    if (!form) throw new Error('正式图块损坏 '+id);
    refs.push({id,path:'AR/story-src/figures/'+id+'.mmd'});
    if (form==='mermaid') {
      refs.push({id,path:canonicalSvgRel(id),optional:true});
      refs.push({id,path:legacySvgRel(id),optional:true});
    }
  }
  lines.forEach((line,i)=>{
    if (skip.has(i)) return;
    const links=imageLinks(line);
    if (links.bad.length) problems.push('损坏的图片引用，第 '+(i+1)+' 行');
    for (const link of links.images) {
      if (link.external || !link.path || path.isAbsolute(link.path)) throw new Error('图不在本地授权目录 '+link.target);
      const rel=path.posix.normalize('AR/'+link.path.replace(/\\/g,'/'));
      const block=spans.find(b=>b.from<i && i<b.to);
      refs.push({id:block?.id ?? rel,path:rel});
    }
  });
  if (problems.length) throw new Error(problems.join('，'));
  return refs;
}

/** SVG 检查器已递归展开嵌套图和样式，返回路径以该 SVG 的上两层目录为根。 */
export function figureFiles(featureRoot,ref) {
  const read = (rel,id=rel)=>{
    const file=resolveAuthorizedPath(featureRoot,[featureRoot],path.resolve(featureRoot,rel));
    if (rel!==path.relative(fs.realpathSync(featureRoot),file).split(path.sep).join('/'))
      throw new Error('图引用经过链接或存在别名 '+rel);
    const bytes=fs.readFileSync(file);
    if (!bytes.length) throw new Error('空图文件 '+rel);
    return {id,path:rel,sha256:shaHex(bytes)};
  };
  const file=path.resolve(featureRoot,ref.path);
  if (ref.optional && !fs.existsSync(file)) return [];
  const files=[read(ref.path,ref.id)];
  if (/\.svg$/i.test(file)) {
    const info=svgFacts(featureRoot,null,file);
    if (!info.deps || info.problems?.length) throw new Error(ref.path+' '+(info.error || info.problems?.join('，') || '依赖不可读'));
    const depBase = info.base ? path.resolve(info.base) : path.resolve(path.dirname(file), '..');
    for (const dep of info.deps) {
      const target = path.resolve(depBase, dep);
      files.push(read(path.relative(featureRoot, target).split(path.sep).join('/')));
    }
  }
  return files;
}

export function figureAssets(featureRoot,story) {
  const rows=new Map();
  for (const ref of figureReferences(story)) {
    for (const asset of figureFiles(featureRoot,ref)) rows.set(asset.path,asset);
  }
  for (const b of inspect(featureRoot,story).blocks) {
    if (b.problem) throw new Error(b.problem);
    if (b.drift)
      throw new Error('图源与正文不一致 '+b.id);
  }
  return [...rows.values()];
}

/**
 * 核实受管草稿中内嵌图块、编辑源片段定位与镜像一致性（补充宿主文件级摘要检查）。
 * 检查：重复图号、缺片段（#id）、旧镜像漂移、错位同名图及显示副本/PNG 冒充编辑源。
 */
export function validateDraftFigureSources(featureRoot, storyText, editorSources = []) {
  const problems = [];
  const inspected = inspect(featureRoot, storyText);
  problems.push(...inspected.problems);
  const blockIds = new Set(inspected.blocks.map(b => b.id));
  for (const b of inspected.blocks) {
    if (b.problem) problems.push(b.problem);
    if (b.drift) problems.push(`图块 ${b.id} 正文与镜像 AR/story-src/figures/${b.id}.mmd 不一致`);
    const loc = resolveSvgLocation(featureRoot, b.id);
    if (loc.conflict) problems.push(loc.conflict);
    // 已在正文中显示的同号增强图必须通过同版图源绑定核验；未切入的旧图不阻塞有效 Mermaid
    if (b.form === 'svg' && !b.problem) {
      const gap = svgGap(featureRoot, b.id, b.src);
      if (gap) problems.push(`图块 ${b.id}：${gap.reason}`);
    }
  }
  const byResource = new Set();
  for (const rel of editorSources ?? []) {
    const res = String(rel?.resource ?? '').replace(/\\/g, '/');
    const src = String(rel?.source ?? '').replace(/\\/g, '/');
    if (!res || !src) { problems.push('editor_sources 条目缺少 resource 或 source'); continue; }
    if (byResource.has(res)) problems.push(`editor_sources 重复声明成果：${res}`);
    byResource.add(res);
    const [srcFile, fragment] = src.split('#');
    if (/\.(?:png|jpe?g|webp|gif)$/i.test(srcFile) || /\/AR\/(?:figures\/(?:publish|local|original)|story-src\/views)\//i.test(`/${srcFile}`)) {
      problems.push(`显示副本或 PNG 不得反充编辑源：${src}`);
      continue;
    }
    const resStem = path.posix.basename(res, path.posix.extname(res));
    if (fragment) {
      if (srcFile.endsWith('AR/story.md')) {
        if (!blockIds.has(fragment)) {
          problems.push(`内嵌编辑源片段不存在：${src}（正文中未找到图块 ${fragment}）`);
        } else if (resStem && blockIds.has(resStem) && fragment !== resStem) {
          problems.push(`显示副本 ${res} 的编辑源片段 #${fragment} 与图号 ${resStem} 跨图不符`);
        }
      }
    }
  }
  return { ok: !problems.length, problems };
}

/**
 * 纯内存图块与图源一致性核对（零磁盘扫描，仅读取显式传入的已授权字节）。
 * 未随本次输入传入的 .mmd / .svg 记入 unverified_not_in_input，绝不越界读盘。
 */
export function validateDraftFigureSourcesInMemory(storyText, providedFiles = new Map(), editorSources = [], storyDirRel = 'AR') {
  const problems = [];
  const unverified = [];
  const lines = String(storyText ?? '').split(/\r?\n/);
  const { spans: blocks, problems: markProblems } = markPairs(lines, FIGURE_MARK, '图块');
  problems.push(...markProblems);
  const fenced = new Set(fenceRanges(lines).flatMap(rowsOf));
  const old = lines.findIndex((l, i) => !fenced.has(i) && OLD_SLOT.test(l.trim()));
  if (old >= 0) {
    problems.push(`第 ${old + 1} 行存在不受支持的补充阅读槽标记：当前仅支持同号图块（story-figure），请先在原版本收口或移除后再继续`);
  }
  const cleanDir = String(storyDirRel || 'AR').replace(/\\/g, '/').replace(/^\/+|\/+$/g, '');
  const joinStoryDir = rel => (cleanDir && cleanDir !== '.' ? `${cleanDir}/${rel}` : rel);
  const readMemUtf8 = (rel) => {
    const buf = providedFiles.get(rel);
    return buf ? lf(Buffer.isBuffer(buf) ? buf.toString('utf8') : String(buf)) : null;
  };
  const blockIds = new Set(blocks.map(b => b.id));
  for (const b of blocks) {
    const form = formOf(b);
    const at = `图块 ${b.id}（第 ${b.from + 1}–${b.to + 1} 行）`;
    if (!form) {
      problems.push(`${at} 里不是一个 Mermaid 围栏，也不是指向 figures/publish/${b.id}.svg（或 figures/${b.id}.svg）的单行图片引用`);
      continue;
    }
    const mmdRel = joinStoryDir(`story-src/figures/${b.id}.mmd`);
    const mmdText = readMemUtf8(mmdRel);
    if (mmdText === null) {
      unverified.push({ kind: 'figure_source', id: b.id, path: mmdRel, status: 'unverified_not_in_input' });
    } else if (form === 'mermaid') {
      if (mermaidBody(mmdText).join('\n') !== b.body.join('\n')) {
        problems.push(`图块 ${b.id} 正文与传入镜像 ${mmdRel} 不一致`);
      }
    } else if (form === 'svg') {
      const imgMeta = parseFigureImageLine(b.body[0], b.id);
      const svgRel = joinStoryDir(imgMeta?.target || `figures/publish/${b.id}.svg`);
      const svgText = readMemUtf8(svgRel);
      if (svgText === null) {
        unverified.push({ kind: 'figure_svg', id: b.id, path: svgRel, status: 'unverified_not_in_input' });
      } else {
        const m = SOURCE_BINDING_RE.exec(svgText);
        const boundSha = m ? m[1].toLowerCase() : null;
        const currentSha = shaHex(Buffer.from(mmdText, 'utf8'));
        if (!boundSha) {
          problems.push(`图块 ${b.id}：传入显示件 ${svgRel} 缺少同版图源绑定摘要`);
        } else if (boundSha !== currentSha) {
          problems.push(`图块 ${b.id}：传入显示件 ${svgRel} 绑定旧源 ${boundSha.slice(0, 12)}，与 ${mmdRel}（${currentSha.slice(0, 12)}）不符`);
        }
      }
    }
  }
  const byResource = new Set();
  for (const rel of editorSources ?? []) {
    const res = String(rel?.resource ?? '').replace(/\\/g, '/');
    const src = String(rel?.source ?? '').replace(/\\/g, '/');
    if (!res || !src) { problems.push('editor_sources 条目缺少 resource 或 source'); continue; }
    if (byResource.has(res)) problems.push(`editor_sources 重复声明成果：${res}`);
    byResource.add(res);
    const [srcFile, fragment] = src.split('#');
    if (/\.(?:png|jpe?g|webp|gif)$/i.test(srcFile) || /\/AR\/(?:figures\/(?:publish|local|original)|story-src\/views)\//i.test(`/${srcFile}`)) {
      problems.push(`显示副本或 PNG 不得反充编辑源：${src}`);
      continue;
    }
    const resStem = path.posix.basename(res, path.posix.extname(res));
    if (fragment && srcFile.endsWith('AR/story.md')) {
      if (!blockIds.has(fragment)) {
        problems.push(`内嵌编辑源片段不存在：${src}（正文中未找到图块 ${fragment}）`);
      } else if (resStem && blockIds.has(resStem) && fragment !== resStem) {
        problems.push(`显示副本 ${res} 的编辑源片段 #${fragment} 与图号 ${resStem} 跨图不符`);
      }
    }
  }
  return { ok: !problems.length, problems, unverified_not_in_input: unverified };
}
