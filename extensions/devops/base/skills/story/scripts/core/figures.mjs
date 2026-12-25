/**
 * 正式图、同图增强 SVG 视图、SVG 安检和看图要求。
 */
import * as fs from 'node:fs';
import * as os from 'node:os';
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
const bytesOf = (file) => { try { return fs.readFileSync(file); } catch { return null; } };
const SOURCE_BINDING_RE = /<!--\s*story-figure-source-sha256:([0-9a-f]{64})\s*-->/i;
const lf = text => (text === null ? null : text.replace(/\r\n/g, '\n'));
const textOf = bytes => (bytes ? bytes.toString('utf8') : null);
const srcRel = id => `AR/story-src/figures/${id}.mmd`;
/** 本轮候选里与 `AR/` 下同一位置的那份。现稿没有候选，原样返回。 */
const candidateRel = (storyRel, rel) => (storyRel === 'AR/story.md' ? rel : `${path.posix.dirname(storyRel)}/${rel.slice(3)}`);
/**
 * 看这份稿的图时怎样取件：按本单相对路径给字节，没有这个文件 `null`，不在本次可读范围 `undefined`。
 * 看候选稿时先取候选目录里的图和图源，没有才取现场。`live` 限定现场能读哪些，不给就照本单目录读。
 */
export function figureReader(featureRoot, storyRel, live = null) {
  const disk = rel => bytesOf(path.join(featureRoot, ...rel.split('/'))), from = live ?? disk;
  return rel => (storyRel === 'AR/story.md' ? null : disk(candidateRel(storyRel, rel))) ?? from(rel);
}
const canonicalSvgRel = id => `AR/figures/publish/${id}.svg`;
const legacySvgRel = id => `AR/figures/${id}.svg`;
const refLine = (id, ref = `figures/publish/${id}.svg`, alt = id) => `![${alt || id}](${ref})`;
function beginMarker(id, alt) {
  const clean = String(alt ?? '').replace(/["\r\n]/g, ' ').replace(/-->/g, '—>').trim();
  return clean && clean !== id
    ? `<!-- story-figure:${id}:begin alt="${clean}" -->`
    : `<!-- story-figure:${id}:begin -->`;
}

/** 一张图的增强图在哪。`bytes` 为 `undefined` 表示不在本次可读范围，没有读。 */
function resolveSvgLocation(id, read) {
  const pubRel = canonicalSvgRel(id), legRel = legacySvgRel(id), pub = read(pubRel), leg = read(legRel);
  if (!pub && leg) return { rel: legRel, ref: `figures/${id}.svg`, bytes: leg, conflict: null };
  return { rel: pubRel, ref: `figures/publish/${id}.svg`, bytes: pub,
    conflict: pub && leg && !pub.equals(leg) ? `同时存在新版 ${pubRel} 与旧版 ${legRel} 且内容不同：请保留确认版本后重试` : null };
}

const mermaidBody = src => ['```mermaid', ...src.replace(/\r?\n$/, '').split(/\r?\n/), '```'];
function svgFacts(id, file) {
  if (!fs.existsSync(file)) return { missing: true };
  const result = runPython(DOCX_SVG, ['--check-svg', file, ...id ? ['--id', id] : [], '--json']);
  try {
    const facts = JSON.parse(result.stdout);
    if (Array.isArray(facts?.problems)) return facts;
  } catch { /* 使用转换器的实际诊断 */ }
  return { error: result.error || result.output || '图依赖不可读' };
}

/**
 * 候选图的依赖可能还在现场：把它和引用到的文件按原相对位置摆到一处再查。`read` 按本单相对路径给字节。
 * 依赖不在本次可读范围时没有读，也就查不了，只返回 `unread`。
 */
export function stagedSvgFacts(rel, read, id = null) {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'story-svg-')), seen = new Set(), queue = [rel], unread = [];
  try {
    for (const p of queue) {
      const bytes = seen.has(p) ? null : read(p);
      seen.add(p);
      if (bytes === undefined) unread.push(p);
      if (!bytes) continue;
      const to = resolveAuthorizedPath(dir, [dir], path.join(dir, ...p.split('/')));
      fs.mkdirSync(path.dirname(to), { recursive: true });
      fs.writeFileSync(to, bytes);
      if (/\.svg$/i.test(p)) queue.push(...checkSvgText(p, bytes.toString('utf8'), 'AR').refs.map(r => r.to));
    }
    return unread.length ? { unread } : svgFacts(id, path.join(dir, ...rel.split('/')));
  } finally { fs.rmSync(dir, { recursive: true, force: true }); }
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

/** 带标记的图块和写坏的标记。`form` 为空表示块里既不是 Mermaid 围栏，也不是同号 SVG。 */
export function figureBlocks(storyText) {
  const lines = String(storyText ?? '').split(/\r?\n/);
  const { spans, problems } = markPairs(lines, FIGURE_MARK, '图块');
  const fenced = new Set(fenceRanges(lines).flatMap(rowsOf));
  const old = lines.findIndex((l, i) => !fenced.has(i) && OLD_SLOT.test(l.trim()));
  if (old >= 0) {
    problems.push(`第 ${old + 1} 行存在不受支持的补充阅读槽标记：当前仅支持同号图块（story-figure），请先在原版本收口或移除后再继续`);
  }
  for (const b of spans) b.form = formOf(b);
  return { lines, blocks: spans, problems };
}

export const badBlock = b => `图块 ${b.id}（第 ${b.from + 1}–${b.to + 1} 行）里不是一个 Mermaid 围栏，也不是指向 figures/publish/${b.id}.svg（或 figures/${b.id}.svg）的单行图片引用`;
/** 正文里的图与同号图源是不是同一份。 */
export const sameDiagram = (block, mmd) => mermaidBody(lf(mmd)).join('\n') === block.body.join('\n');
/** SVG 是照哪一版图源做的：没写返回 null，否则返回写入的摘要与当前图源摘要。 */
export function svgBinding(svg, mmd) {
  const bound = SOURCE_BINDING_RE.exec(svg)?.[1].toLowerCase() ?? null;
  return { bound, current: shaHex(Buffer.from(lf(mmd), 'utf8')) };
}

/** 正文里的图块，各带同号图源和两边差异。图源不在可读范围的标 `unread`，不当成缺失。 */
function inspect(raw, read) {
  const { lines, blocks, problems } = figureBlocks(raw);
  for (const b of blocks) {
    b.imgMeta = b.form === 'svg' ? parseFigureImageLine(b.body[0], b.id) : null;
    b.alt = b.imgMeta?.alt || b.markAlt || b.id;
    const src = read(srcRel(b.id));
    b.unread = src === undefined;
    b.src = lf(textOf(src));
    b.drift = b.form==='mermaid' && b.src!==null && !sameDiagram(b, b.src);
    b.problem = b.src === null && !b.unread ? `图块 ${b.id}（第 ${b.from + 1}–${b.to + 1} 行）的源 AR/story-src/figures/${b.id}.mmd 不在：从备份或真实依据恢复源`
      : b.form ? null : badBlock(b);
    if (b.drift) {
      const story_source = b.body.slice(1, -1).join('\n') + '\n', mirror_source = b.src;
      b.driftDiff = { story_sha256: shaHex(Buffer.from(story_source, 'utf8')), mirror_sha256: shaHex(Buffer.from(mirror_source, 'utf8')), story_source, mirror_source };
    }
  }
  return { raw, lines, blocks, problems };
}

/** 正文与同号图源对不上的图，各带两侧当前摘要，供选定同步方向。`read` 按本单相对路径取图源。 */
export const figureDrift = (storyText, read) => inspect(storyText, read).blocks.filter(b => b.drift)
  .map(b => ({ id: b.id, story_sha256: b.driftDiff.story_sha256, mirror_sha256: b.driftDiff.mirror_sha256 }));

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

const notRead = rels => ({ state: 'unverified', reason: `${rels.join('、')} 不在本次可读范围，没有读，也没有核。要改这张图，先开一轮更新并把它列入 targets，在候选里做` });

function svgGap(id, mmd, loc, read) {
  if (loc.conflict) return { state: 'svg-invalid', reason: loc.conflict };
  if (loc.bytes === undefined) return notRead([loc.rel]);
  if (!loc.bytes) return { state: 'no-svg', reason: `还没有增强阅读图 ${loc.rel}：按 reference/svg.md 依 ${id}.mmd 制作` };
  const facts = stagedSvgFacts(loc.rel, read, id);
  if (facts.unread) return notRead(facts.unread);
  if (facts.error || facts.problems.length) {
    return {
      state: 'svg-invalid',
      reason: facts.error ? `结构检查跑不起来（${facts.error}）` : `结构检查没过：${facts.problems.join('；')}`,
    };
  }
  const { bound: boundSha, current: currentSha } = svgBinding(textOf(loc.bytes), mmd);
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
  return null;
}

// 先保留已分配的图号，再按正文顺序为普通围栏分配。查询和实际动作使用同一现场。
function viewPlan(featureRoot,storyRel,read) {
  const raw=textOf(bytesOf(path.join(featureRoot,storyRel)));
  if (raw===null) return {raw,blocks:[],problems:[]};
  const v=inspect(raw,read);
  const plain=diagrams(v.lines,v.blocks).filter(f=>!f.prepared)
    .map((f)=>{ const src=read(srcRel(f.id)); return {...f,form:'mermaid',src:lf(textOf(src)),unread:src===undefined}; });
  v.blocks=[...v.blocks.map(b=>({...b,prepared:true})),...plain].sort((a,b)=>a.from-b.from);
  for (const b of v.blocks) {
    const {id,prepared,form}=b;
    const svgLoc=resolveSvgLocation(id,read), hasSvg=Boolean(svgLoc.bytes);
    b.svgRef=svgLoc.ref;
    // 写出的位置：看候选时都在候选目录里
    const paths={story:storyRel,source:candidateRel(storyRel,srcRel(id)),svg:candidateRel(storyRel,svgLoc.rel)};
    let state, reason;
    if (!prepared) {
      const occupied=b.src!==null || hasSvg;
      if (occupied && b.src!==b.source+'\n') {
        state='source-conflict';
        reason='预定图号已有其他图源或孤立显示件，先核对原件，保留现场';
      } else {
        state='inline';
        reason=b.unread ? '内嵌图可直接阅读。同号图源的位置不在本次可读范围，要增强先开一轮更新，把 paths 里的图源和图列入 targets，在候选里准备'
          : '内嵌图可直接阅读。获准增强才按 paths 留写前快照，再 prepare --id '+id;
      }
    } else if (b.problem) {
      state='blocked';
      reason=b.problem;
    } else if (b.unread) {
      ({state,reason}=notRead([srcRel(id)]));
    } else if (b.drift) {
      state = 'source-drift';
      reason = '正文与镜像不同，保留双方。先核双方差异与人改，再用 --sync story 或 --sync mirror 明确同步方向并重核显示件';
    } else if (form!=='svg' && !hasSvg) {
      state='no-svg';
      reason=svgLoc.bytes===undefined ? '镜像已同步，本次交付没有列出这张的增强图。可继续使用内嵌图' : '镜像已同步，未制作增强图。可继续使用内嵌图';
    } else {
      const gap=svgGap(id,b.src,svgLoc,read);
      state=gap?.state ?? 'ready';
      reason=gap?.reason ?? '仅结构可切换，图义与实际显示效果待人核对';
    }
    b.info={id,line:b.from+1,form,prepared,paths,state,reason,display_ready:state==='ready',...(b.driftDiff ? {drift_diff:b.driftDiff} : {})};
  }
  return {...v,raw};
}

/** 只看。`read` 见 `figureReader()`。 */
export function readingWork(featureRoot,storyRel,read) {
  const {blocks,problems}=viewPlan(featureRoot,storyRel,read);
  const figures=blocks.map(b=>b.info);
  const items=figures.filter(f=>f.state!=='inline' && !(f.state==='no-svg' && f.form==='mermaid'))
    .map(({id,line,form,state,reason,display_ready})=>({id,line,form,state,reason,display_ready,display_state:state}));
  const gaps=[...problems,...items.filter(i=>!i.display_ready).map(i=>i.id+'：'+i.reason)];
  return {applicable:!!(figures.length || problems.length),complete:!gaps.length,items,figures,
    active_svg_ids:figures.filter(f=>f.form==='svg').map(f=>f.id),problems,
    next:gaps.length ? gaps.join('。') : null};
}

/** 准备或切换，只写 `storyRel` 这份稿和它的图源。现稿现在能不能写、候选是不是本轮的，由调用方先核。 */
export function switchView(featureRoot,storyRel,read,mode,{id='',recoverFromMirror=false,syncFrom=null,expectedStorySha=null,expectedMirrorSha=null}={}) {
  const out={changed:false,problems:[],notes:[],kept:[],counts:{mermaid:0,svg:0},writes:[]};
  if (!['prepare','mermaid','svg','toggle'].includes(mode)) throw new Error('未知显示方式 '+mode);
  if (syncFrom && !['story', 'mirror'].includes(syncFrom)) throw new Error('无效同步方向 ' + syncFrom + '（仅支持 story 或 mirror）');
  const v=viewPlan(featureRoot,storyRel,read);
  if (v.raw===null) {
    if (mode!=='mermaid') out.problems.push(`${storyRel} 不在`);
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
    const blind=b.unread && (mode==='prepare' || (mode==='mermaid' && b.form==='svg'));
    if (info.state==='source-conflict' || blind || (b.problem && !recover) || (info.state==='source-drift' && mode!=='prepare')) {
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
      if (!info.display_ready) {
        // 请求 SVG 但当前缺同版依据时：保留已有正文块与原 SVG 不动，只报告缺口原因，绝不改写成 Mermaid 后宣称 kept
        out.kept.push({id:b.id,reason:info.reason});
      } else if (b.form!=='svg') {
        const line = refLine(b.id, b.svgRef, b.alt || b.id);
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
  if (after!==v.raw) writes.push([storyRel,after]);
  for (const [rel,text] of writes) {
    const file=path.join(featureRoot,rel);
    if (path.relative(fs.realpathSync(featureRoot),resolveAuthorizedPath(featureRoot,[featureRoot],file)).split(path.sep).join('/')!==rel)
      throw new Error('拒绝通过链接覆盖 '+rel);
    const before=fs.existsSync(file)?fs.readFileSync(file):null;
    if (rel===storyRel && before?.toString('utf8')!==v.raw)
      throw new Error('正文在准备期间已变，请保留现场并重新查询');
    if (rel!==storyRel) {
      const selectedSource=selected.find(b=>b.info.paths.source===rel);
      if ((before && !selectedSource.prepared) || lf(textOf(read(srcRel(selectedSource.id))))!==selectedSource.src)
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

/**
 * 一张图和它引用到的文件。SVG 检查器已递归展开嵌套图和样式，返回路径以该 SVG 的上两层目录为根。
 * 给了 `from` 就只经它取字节（按本单相对路径，范围外 `undefined`、不在 `null`），取不到的不列，也不启动检查器。
 */
export function figureFiles(featureRoot,ref,from=null) {
  if (from) {
    const rows = new Map(), queue = [ref.path];
    for (const rel of queue) {
      const bytes = rows.has(rel) ? null : from(rel);
      if (!bytes) continue;
      rows.set(rel, { id: rel === ref.path ? ref.id : rel, path: rel, sha256: shaHex(bytes) });
      if (/\.svg$/i.test(rel)) queue.push(...checkSvgText(rel, bytes.toString('utf8'), 'AR').refs.map(r => r.to));
    }
    return [...rows.values()];
  }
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
    const info=svgFacts(null,file);
    if (!info.deps || info.problems?.length) throw new Error(ref.path+' '+(info.error || info.problems?.join('，') || '依赖不可读'));
    const depBase = info.base ? path.resolve(info.base) : path.resolve(path.dirname(file), '..');
    for (const dep of info.deps) {
      const target = path.resolve(depBase, dep);
      files.push(read(path.relative(featureRoot, target).split(path.sep).join('/')));
    }
  }
  return files;
}

export function figureAssets(featureRoot,story,read=null) {
  const rows=new Map();
  for (const ref of figureReferences(story)) {
    for (const asset of figureFiles(featureRoot,ref,read)) rows.set(asset.path,asset);
  }
  for (const b of inspect(story,read ?? figureReader(featureRoot,'AR/story.md')).blocks) {
    if (b.problem) throw new Error(b.problem);
    if (b.drift)
      throw new Error('图源与正文不一致 '+b.id);
  }
  return [...rows.values()];
}

const TAG_RE = /<[a-z!?/](?:"[^"]*"|'[^']*'|[^'">])*>/gi;

function svgReferences(raw) {
  const refs = [];
  for (const re of [
    /\b(?:xlink:)?href\s*=\s*["']([^"']+)["']/gi, /<image\b[^>]*\bsrc\s*=\s*["']([^"']+)["']/gi,
    /url\(\s*["']?([^"')]+?)["']?\s*\)/gi, /@import\s+(?:url\(\s*)?["']([^"']+)["']/gi,
  ]) for (const m of raw.matchAll(re)) refs.push(m[1].trim());
  return [...new Set(refs.filter(Boolean))];
}

/**
 * SVG 的文本级安检：不启动进程，不能证明 XML 完全合法。只允许片内引用和交付范围内的相对资源。
 * 返回写错的地方 `problems` 和它引用的本地资源 `refs`（换算成工程相对路径）。
 */
export function checkSvgText(rel, text, scopeDir) {
  const problems = [], refs = [], raw = String(text ?? '').replace(/<!--[\s\S]*?-->/g, '');
  const bad = why => problems.push(`SVG 资源 ${rel} ${why}`);
  if (!/<svg\b/i.test(raw)) { bad('缺少 <svg> 根元素'); return { problems, refs }; }
  if (!/xmlns\s*=\s*["']http:\/\/www\.w3\.org\/2000\/svg["']/i.test(raw)) bad('缺少标准 SVG 命名空间声明');
  const viewBox = /\bviewBox\s*=\s*["']([^"']+)["']/i.exec(raw);
  const nums = viewBox?.[1].trim().split(/[\s,]+/).map(Number);
  if (!nums) bad('缺少 viewBox 属性');
  else if (nums.length !== 4 || nums.some(n => !Number.isFinite(n)) || nums[2] <= 0 || nums[3] <= 0) bad('的 viewBox 宽高须为正数');
  const tags = raw.match(TAG_RE) ?? [];
  if (/<script\b/i.test(raw) || tags.some(t => /javascript:/i.test(t) || /\son[a-z]{2,}\s*=/i.test(t.replace(/"[^"]*"|'[^']*'/g, '""')))) bad('含有禁止的脚本或事件处理器');
  const dir = path.posix.dirname(rel.split('#')[0]), scope = scopeDir ? `${scopeDir.toLowerCase()}/` : '';
  for (const ref of svgReferences(raw)) {
    if (ref.startsWith('#') || /^data:\s*image\/(?:png|jpeg|jpg|webp|gif);base64,/i.test(ref)) continue;
    if (/^(?:https?:|ftp:|file:|\/\/)/i.test(ref)) { bad(`含有禁止的外部网络或协议引用：${ref}`); continue; }
    if (/^javascript:/i.test(ref)) { bad(`含有禁止的脚本引用：${ref}`); continue; }
    if (/^data:/i.test(ref)) { bad('含有不受支持的 data URI 引用'); continue; }
    let local;
    try { local = decodeURIComponent(ref.split(/[?#]/, 1)[0]); } catch { bad(`引用路径无法解码：${ref}`); continue; }
    if (!local || local.startsWith('/') || /^[A-Za-z]:/.test(local)) { bad(`外部依赖必须为交付范围内相对路径：${ref}`); continue; }
    const to = path.posix.normalize(path.posix.join(dir, local));
    if (to.startsWith('../') || !to.toLowerCase().startsWith(scope)) bad(`引用了越出当前交付范围（${scopeDir || 'AR'}）的资源：${ref}（解析为 ${to}）`);
    else refs.push({ ref, to });
  }
  return { problems, refs };
}

/** Mermaid 的图种，用来对上用户说的“流程图”“时序图”“状态图”。 */
export function diagramType(code) {
  const word = /^\s*(?:%%[^\n]*\n\s*)*(flowchart|graph|sequenceDiagram|stateDiagram(?:-v2)?)\b/i.exec(code)?.[1]?.toLowerCase();
  return word ? word.startsWith('sequence') ? 'sequence' : word.startsWith('state') ? 'state' : 'flow' : null;
}

const QUOTED = /(?<ticks>`+)[\s\S]*?\k<ticks>|“[^”]*(?:”|$)|‘[^’]*(?:’|$)|「[^」]*(?:」|$)|『[^』]*(?:』|$)|«[^»]*(?:»|$)|＂[^＂]*(?:＂|$)|"(?:\\.|[^"\\\r\n])*(?:"|$)|(?<![A-Za-z])'(?:\\.|[^'\\\r\n])*(?:'|$)/gmu;

/** 只取用户自己的正面表述，去掉代码、引述和引号内文字。 */
function ownWords(message) {
  const lines = String(message ?? '').split(/\r?\n/), fenced = new Set(fenceRanges(lines).flatMap(rowsOf));
  return lines.map((l, i) => (fenced.has(i) ? '' : l)).join('\n').replace(/^[\x20\t]*(?:>|&gt;).*|^(?: {4}|\t).*/gm, '\n').replace(QUOTED, '\n');
}

const TYPE_WORDS = [
  ['流程图', 'flow', /流程图|flowchart/i], ['时序图', 'sequence', /时序图|sequence diagram/i], ['状态图', 'state', /状态图|state diagram/i],
].map(([name, type, word]) => ({ name, type, word, asked: new RegExp(`(?:^|[\\s，、：:检看查对视验和与及]|所有|每张|本单|的)(?:${word.source})`, 'i') }));

/** 这句话指的是哪些图。`wanted` 是点到的图种，稿里没有时 `figures` 为空。 */
function askedFigures(clause, figures) {
  const generic = /^(?:流程图|时序图|状态图|图|图示|图形|图表|配图|图片|Mermaid\s*图|SVG\s*图)$/i;
  const named = figures.filter(f => [f.subject, ...(f.subject.includes('#') ? [] : [path.posix.basename(f.subject)]),
    ...f.labels.filter(label => /图|diagram|chart/i.test(label) && !generic.test(label))].some(name => name && clause.toLowerCase().includes(name.toLowerCase())));
  if (named.length) return { figures: named, wanted: [] };
  const types = TYPE_WORDS.filter(t => t.asked.test(clause));
  if (types.length) return { figures: figures.filter(f => types.some(t => f.type === t.type || f.labels.some(label => t.word.test(label)))), wanted: types.map(t => t.name) };
  if (/Mermaid\s*(?:图|diagram|diagrams)/i.test(clause)) return { figures: figures.filter(f => f.kind === 'mermaid'), wanted: ['Mermaid 图'] };
  if (/SVG\s*(?:图|diagram|diagrams)/i.test(clause)) return { figures: figures.filter(f => f.kind === 'svg'), wanted: ['SVG 图'] };
  const all = /(?:Story|文稿|正文|稿件)\s*(?:(?:中|里|内|的|所有|全部|各|每张|每幅)\s*)*(?:图示|配图|图形|图表|图片|图)(?![义意])/i.test(clause)
    || /(?:所有|全部|每张|每幅|本单)\s*(?:图示|配图|图形|图表|图片|图)(?![义意])/i.test(clause)
    || /(?:目检|目视(?:检查)?|查看|看|检查|核对|核验)\s*(?:这些|本次|本单)?\s*(?:图示|配图|图形|图表|图片|图)(?![义意])/i.test(clause)
    || /\b(?:Story(?:'s)?\s+(?:all\s+)?|all\s+|each\s+)(?:diagrams?|figures?|images?)\b/i.test(clause);
  return all ? { figures, wanted: ['正式图'] } : { figures: [], wanted: [] };
}

const ASPECTS = [
  ['clipping', /裁切|裁剪|clipping|cropping/i], ['obstruction', /遮挡|重叠|overlap|occlusion/i],
  ['layout', /排版|布局|可读性|readability|layout/i], ['arrows', /箭头落点|arrowheads?/i],
  ['appearance', /视觉(?:呈现|还原|一致)|实际显示|画面呈现|visual (?:appearance|presentation)|rendered appearance/i],
];

function displayDirective(text) {
  const aspects = ASPECTS.filter(([, re]) => re.test(text)).map(([name]) => name);
  const sourceOnly = [...text.matchAll(/(?:只+|仅+)(?:需|要)?(?:核|检查|核对|确认)?(?:业务)?图义|(?:source|semantics) only/gi)]
    .some(m => !/(?:不(?:能|可以|可|要|得|应(?:该|当)?|该|是|许|用|需要|必)|并非|无需|(?<!分)别)\s*(?:再\s*)?$|\b(?:not|cannot|can't|don't|do not|must not|should not)\s*$/i.test(text.slice(0, m.index)));
  const negative = /(?:无需|不用|不必|不需要|不要求|取消|撤回|不要)\s*(?:(?:再|实际|额外|单独|做|进行|此前的|之前的|刚才的|上述)\s*)*(?:目检|目视|视觉|查看|看|检查|核对|核验|验证|显示|呈现)|(?:无需|不用|不必|不需要|不要求)\s*对[^，,。]{1,40}(?:目检|目视|视觉检查)|(?:do not|no need to)\s+(?:visually|inspect|view|check)/i.test(text);
  const action = /目检|目视|视觉(?:检查|核对|核验|复核|验收|还原)|visually (?:inspect|check|review)|visual inspection/i.test(text)
    || (aspects.length > 0 && /看|查看|检查|核对|核验|验证|确认|inspect|check|review/i.test(text));
  return { aspects, sourceOnly, negative, action };
}

/** 说的是应用页面或参考图，不是这份稿件里的图。 */
const elsewhere = text => !/Story|文稿|稿件|正文/i.test(text) && /真机|应用(?:页面|界面)|页面|界面|\bUI\b|原型图|参考图|截图/i.test(text);

function clausesOf(message, figures) {
  const clauses = [];
  const shape = (text) => {
    const d = displayDirective(text), asked = askedFigures(text, figures);
    return { instruction: d.action || d.sourceOnly || d.negative, target: asked.figures.length + asked.wanted.length > 0, aspect: d.aspects.length > 0 };
  };
  for (const sentence of ownWords(message).split(/[。！？!?；;\r\n]+|(?=更正[：:]|改为[：:])/u)) {
    // 转折两侧各自保留肯定或否定，前半句否定不能取消随后的看图要求
    const [first, ...parts] = sentence.split(/[，,]|(?<!不)但(?:是)?|而是|\bbut\b/iu);
    let current = first;
    for (const part of parts) {
      const left = shape(current), right = shape(part);
      // 只合并互补的对象、动作或观察方面，独立分句不合并
      const joined = !elsewhere(current) && !elsewhere(part) && ((left.target && !left.instruction && right.instruction && !right.target)
        || (left.instruction && right.target && !right.instruction)
        || (left.target && left.instruction && right.aspect && !right.instruction && !right.target)
        || (!left.instruction && !left.target && right.instruction && /^(?:例如|比如|示例|样例|建议|最好|如果方便|有空|可选)\s*[：:]?\s*$/u.test(current.trim())));
      if (joined) current += `，${part}`;
      else { clauses.push(current); current = part; }
    }
    clauses.push(current);
  }
  return clauses;
}

/**
 * 按消息先后取当前仍有效的看图要求，保留出处原话。认不出的新说法由独立读者按原话执行，这里不加词。
 * `figures` 每项给 `{ subject, kind, type, labels }`。`required` 按对象给要求，`unmet` 是点了名而稿里没有的图种。
 */
export function displayRequirements(figures, messages) {
  const active = new Map(figures.map(f => [f.subject, new Map()])), unmet = new Map();
  for (const message of messages ?? []) {
    for (const clause of clausesOf(message.text, figures)) {
      const text = clause.trim();
      if (!text || /^(?:例如|比如|示例|样例)/u.test(text) || elsewhere(text)) continue;
      if (/(?:建议|最好|可以|如果方便|有空|尽量|可选|optional|suggest)/i.test(text) && !/(?:必须|务必|要求|请|must|required)/i.test(text)) continue;
      const { aspects, sourceOnly, negative, action } = displayDirective(text);
      if (!action && !sourceOnly && !(negative && aspects.length)) continue;
      const { figures: hit, wanted } = askedFigures(text, figures), withdraw = negative || sourceOnly;
      if (!hit.length) for (const name of wanted) { if (withdraw) unmet.delete(name); else unmet.set(name, `用户消息 ${message.id}：${text}`); }
      // “不用看裁切”这类更正撤回同一请求此前的看图要求
      const subjects = !hit.length && withdraw && !/图|Mermaid|SVG/i.test(text.replace(/图义/g, '')) ? figures.filter(f => active.get(f.subject).size) : hit;
      for (const { subject } of subjects) {
        const wants = active.get(subject);
        if (!withdraw) for (const aspect of aspects.length ? aspects : ['display']) wants.set(aspect, `用户消息 ${message.id}：${text}`);
        else if (sourceOnly || !aspects.length) wants.clear();
        else { for (const aspect of aspects) wants.delete(aspect); if (!hit.length) wants.delete('display'); }
      }
    }
  }
  return { required: new Map([...active].map(([subject, wants]) => [subject, [...new Set(wants.values())]])), unmet: [...unmet].map(([name, from]) => ({ name, from })) };
}
