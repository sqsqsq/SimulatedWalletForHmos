/**
 * 正式图与同图增强 SVG 视图 + 材料图片身份与落点核对。
 */
import * as fs from 'node:fs';
import * as path from 'node:path';
import { spawnSync } from 'node:child_process';
import { createHash } from 'node:crypto';
import { fileURLToPath } from 'node:url';
import {
  fenceRanges, FIGURE_MARK, markPairs, separateMarks,
} from './story-doc.mjs';
import { imageLinks } from './story-check.mjs';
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
const enhanced = (featureRoot, id, extraIds = null) => fs.existsSync(path.join(featureRoot, 'AR', 'figures', `${id}.svg`))
  || Boolean(extraIds?.has?.(id));
const mermaidBody = src => ['```mermaid', ...src.replace(/\r?\n$/, '').split(/\r?\n/), '```'];
function svgFacts(featureRoot, id, file = path.join(featureRoot, 'AR', 'figures', id + '.svg')) {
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
const RECOVER = 'AR/story.md 里的正式 Mermaid 围栏是图义的唯一编辑位置，AR/story-src/figures/<ID>.mmd 是只读派生镜像；'
  + '当前为 SVG 视图时先跑 `story-cli view --mode mermaid` 切回正式 Mermaid 形态，直接修改 AR/story.md 后跑 `story-cli view --mode prepare` 同步图源；'
  + '管理块结构坏了而边界还认得出、备份 .mmd 还在时，跑 `story-cli view --mode prepare --id <ID>` 从备份重建这一块';

const rowsOf = x => Array.from({ length: x.to - x.from + 1 }, (_, k) => x.from + k);
const refLine = id => `![${id}](figures/${id}.svg)`;

function formOf(block) {
  const b = block.body;
  const fences = fenceRanges(b);
  if (b[0] === '```mermaid' && b[b.length - 1] === '```' && fences.length === 1
      && fences[0].closed && fences[0].from === 0 && fences[0].to === b.length - 1) return 'mermaid';
  if (b.length === 1 && b[0].trim() === refLine(block.id)) return 'svg';
  return null;
}

function inspect(featureRoot, rawOverride = undefined) {
  const raw = rawOverride !== undefined ? rawOverride : readOr(path.join(featureRoot, 'AR', 'story.md'));
  if (raw === null) return { raw };
  const lines = raw.split(/\r?\n/);
  const { spans: blocks, problems } = markPairs(lines, FIGURE_MARK, '图块');
  const fenced = new Set(fenceRanges(lines).flatMap(rowsOf));
  const old = lines.findIndex((l, i) => !fenced.has(i) && OLD_SLOT.test(l.trim()));
  if (old >= 0) {
    problems.push(`第 ${old + 1} 行是旧版的补充阅读槽：本版的增强阅读是正式图的同图 SVG，不再有阅读槽——`
      + '用旧版 `view --mode mermaid` 收起后在旧版收口，或从 init 重起');
  }
  for (const b of blocks) {
    b.form = formOf(b);
    b.src = lf(readOr(srcPath(featureRoot, b.id)));
    const at = `图块 ${b.id}（第 ${b.from + 1}–${b.to + 1} 行）`;
    b.problem = b.src === null ? `${at} 的源 AR/story-src/figures/${b.id}.mmd 不在：从备份或真实依据恢复源`
      : b.form ? null : `${at} 里不是一个 Mermaid 围栏，也不是 ${refLine(b.id)} 这一行`;
  }
  return { raw, lines, blocks, problems };
}

/** 显示视图不改变业务图的结构。只在内存还原同一块，仍要核实实际展示的 SVG。 */
export function structureSource(featureRoot,story) {
  const {blocks,lines,problems} = inspect(featureRoot,story);
  for (const b of blocks.reverse()) {
    if (b.problem) { problems.push(b.problem); continue; }
    if (b.form!=='svg') continue;
    const gap = svgGap(featureRoot,b.id);
    if (gap) problems.push(gap.reason);
    lines.splice(b.from+1,b.to-b.from-1,...mermaidBody(b.src));
  }
  return {text:lines.join('\n'),problems};
}

export function formalFigures(storyText) {
  const lines = String(storyText ?? '').split(/\r?\n/);
  const blocks = markPairs(lines, FIGURE_MARK, '图块').spans;
  return fenceRanges(lines).filter(f => f.lang === 'mermaid' && f.closed).map(f => {
    const block = blocks.find(b => b.from < f.from && b.to > f.to);
    return { id: block?.id ?? null, line: f.from + 1, source: lines.slice(f.from + 1, f.to).join('\n') };
  });
}

function svgGap(featureRoot, id) {
  const facts = svgFacts(featureRoot, id);
  if (facts.missing) return { state: 'no-svg', reason: `还没有增强阅读图 AR/figures/${id}.svg：按 reference/svg.md 依 ${id}.mmd 制作` };
  return facts.error || facts.problems.length ? {
    state: 'svg-invalid',
    reason: facts.error ? `结构检查跑不起来（${facts.error}）` : `结构检查没过：${facts.problems.join('；')}`,
  } : null;
}

export function switchView(featureRoot, mode, { id = '', figureEligibility = null } = {}) {
  const storyPath = path.join(featureRoot, 'AR', 'story.md');
  const out = { changed: false, problems: [], notes: [], kept: [], counts: { mermaid: 0, svg: 0 }, writes: [] };
  const writeTracked = (absFile, text) => {
    const beforeBuf = fs.existsSync(absFile) && fs.statSync(absFile).isFile() ? fs.readFileSync(absFile) : null;
    const afterBuf = Buffer.from(text, 'utf-8');
    if (beforeBuf && beforeBuf.equals(afterBuf)) return false;
    resolveAuthorizedPath(featureRoot,[featureRoot],absFile);
    fs.mkdirSync(path.dirname(absFile), { recursive: true });
    fs.writeFileSync(absFile, afterBuf);
    out.writes.push({
      rel: path.relative(featureRoot, absFile).split(path.sep).join('/'),
      beforeSha: beforeBuf ? shaHex(beforeBuf) : null,
      afterBytes: afterBuf,
    });
    return true;
  };
  const v = inspect(featureRoot);
  if (v.raw === null) {
    if (mode !== 'mermaid') out.problems.push('AR/story.md 不在：视图作用在成文的 story 上');
    return out;
  }
  const eol = v.raw.includes('\r\n') ? '\r\n' : '\n';
  if (id && !ID_RE.test(id)) out.problems.push(`--id ${id} 不是合法的 ID（字母或数字开头，只含字母、数字、-、_）`);
  else if (id && !v.blocks.some(b => b.id === id)) out.problems.push(`没有 ID 为 ${id} 的图块`);
  const broken = [...v.problems, ...v.blocks.filter(b => b.problem && !(mode === 'prepare' && id === b.id && b.src !== null)).map(b => b.problem)];
  out.problems.push(...broken.map(p => `AR/story.md：${p}——${RECOVER}`));
  if (out.problems.length) return out;
  if (!['prepare','mermaid','svg','toggle'].includes(mode)) throw new Error('未知显示方式 ' + mode);
  if (mode === 'toggle') {
    if (!v.blocks.length) return { ...out, notes: ['story 里没有正式图：不需要 SVG'] };
    return switchView(featureRoot, v.blocks.some(b => b.form === 'svg' && (!id || b.id === id)) ? 'mermaid' : 'svg', { id, figureEligibility });
  }

  let next = [...v.lines];
  const replace = [], writes = [];
  const body = (b, rows) => replace.push({ from: b.from + 1, to: b.to - 1, rows });
  const mine = v.blocks.filter(b => !id || b.id === id);
  const syncBlock = (b, msg) => {
    if (b.form !== 'mermaid' || mermaidBody(b.src).join('\n') === b.body.join('\n')) return false;
    const srcText = `${b.body.slice(1, -1).join('\n')}\n`;
    writes.push([srcPath(featureRoot, b.id), srcText]);
    b.src = srcText;
    out.notes.push(msg);
    return true;
  };
  if (mode === 'prepare' && id) {
    const b = mine[0];
    if (b.problem) {
      body(b, mermaidBody(b.src));
      out.notes.push(`${id}：已从备份镜像 ${id}.mmd 重建这一块`);
    } else if (b.form === 'mermaid') {
      if (!syncBlock(b, `${id}：图块完整，已保留正文 Mermaid 并同步派生镜像 ${id}.mmd（已有同图 SVG 需重新审查）`)) {
        out.notes.push(`${id}：图块完整且与派生镜像一致，未覆盖正文`);
      }
    } else {
      out.notes.push(`${id}：图块当前为完整 SVG 阅读视图，未覆盖正文——如需切回 Mermaid 请跑 view --mode mermaid --id ${id}`);
    }
  } else if (mode === 'prepare') {
    for (const b of v.blocks) syncBlock(b, `${b.id}：正文 Mermaid 已更新，已同步派生镜像 ${b.id}.mmd（已有同图 SVG 需重新审查）`);
    const managed = new Set(v.blocks.flatMap(rowsOf));
    const used = new Set(v.blocks.map(x => x.id));
    for (const f of fenceRanges(v.lines)) {
      if (f.lang !== 'mermaid' || !f.closed || managed.has(f.from)) continue;
      const inner = v.lines.slice(f.from + 1, f.to).join('\n');
      let fid = `fig-${createHash('sha256').update(inner).digest('hex').slice(0, 8)}`;
      for (let k = 2; used.has(fid); k += 1) fid = `${fid.replace(/-\d+$/, '')}-${k}`;
      used.add(fid);
      const have = lf(readOr(srcPath(featureRoot, fid)));
      if (have !== null && have !== `${inner}\n`) {
        out.problems.push(`AR/story.md：第 ${f.from + 1} 行的图要建的源 ${fid}.mmd 已在且内容不同——不覆盖已有的源，先查明它属于哪张图`);
        continue;
      }
      replace.push({ from: f.from, to: f.to, rows: [`<!-- story-figure:${fid}:begin -->`, ...mermaidBody(`${inner}\n`), `<!-- story-figure:${fid}:end -->`] });
      writes.push([srcPath(featureRoot, fid), `${inner}\n`]);
    }
    if (out.problems.length) return out;
  } else if (mode === 'mermaid') {
    for (const b of mine) {
      if (b.form === 'svg') body(b, mermaidBody(b.src));
      else syncBlock(b, `${b.id}：正文 Mermaid 与派生镜像 ${b.id}.mmd 不同，已按正文同步镜像（保留正文改动，已有同图 SVG 需重新审查）`);
    }
  } else if (mode === 'svg') {
    for (const b of mine) {
      if (b.form==='mermaid' && mermaidBody(b.src).join('\n')!==b.body.join('\n')) {
        out.problems.push(b.id+' 的正文与源不一致，保留正文。先核对源和对应 SVG，再按授权 prepare');
        continue;
      }
      if (b.form !== 'svg' && !enhanced(featureRoot, b.id)) continue;
      const gap = svgGap(featureRoot, b.id) ?? (typeof figureEligibility === 'function' ? figureEligibility(b.id) : null);
      if (!gap) { if (b.form !== 'svg') body(b, [refLine(b.id)]); continue; }
      out.kept.push({ id: b.id, reason: gap.reason });
      out.notes.push(`${b.id}：${gap.reason}${b.form === 'svg' ? '，已收回 Mermaid' : '，保持 Mermaid'}`);
      if (b.form === 'svg') body(b, mermaidBody(b.src));
    }
  }
  for (const r of replace.sort((a, b) => b.from - a.from)) next.splice(r.from, r.to - r.from + 1, ...r.rows);
  if (mode === 'prepare' || replace.length) next = separateMarks(next);
  for (const [file, text] of writes) {
    writeTracked(file, text);
  }
  const after = next.join(eol);
  if (after !== v.raw) {
    writeTracked(storyPath, after);
    out.changed = true;
  }
  for (const b of markPairs(next, FIGURE_MARK, '图块').spans) {
    const form = formOf(b);
    if (form) out.counts[form] += 1;
  }
  return out;
}

export function readingWork(featureRoot, rawOverride = undefined, { extraFigureIds = null } = {}) {
  const v = inspect(featureRoot, rawOverride);
  if (v.raw === null) return { applicable: false, complete: true, items: [], figures: [], active_svg_ids: [], problems: [], next: null };
  const problems = [...v.problems, ...v.blocks.filter(b => b.problem).map(b => b.problem)];
  const figures = v.blocks.map(b => ({ id: b.id, form: b.form, line: b.from + 1 }));
  const activeSvgIds = figures.filter(f => f.form === 'svg').map(f => f.id);
  if (!v.blocks.length && !problems.length) return { applicable: false, complete: true, items: [], figures: [], active_svg_ids: [], problems: [], next: null };
  const items = v.blocks.filter(b => enhanced(featureRoot, b.id, extraFigureIds)).map((b) => {
    const gap = b.problem ? { state: 'blocked', reason: '图块结构或源有问题，先修（见 problems）' } : svgGap(featureRoot, b.id);
    return {
      id: b.id,
      line: b.from + 1,
      form: b.form,
      display_ready: !gap,
      display_state: gap?.state ?? 'ready',
      state: gap?.state ?? 'ready',
      reason: gap?.reason ?? '',
    };
  });
  const complete = !problems.length && items.every(i => i.state === 'ready');
  const rows = [...problems, ...items.filter(i => i.state !== 'ready').map(i => `${i.id}：${i.reason}`)];
  return {
    applicable: true, complete, items, figures, active_svg_ids: activeSvgIds, problems,
    next: complete ? null : `先修齐正式图源与 SVG 资产：${rows.join('；')}`,
  };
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
    if (form==='mermaid') refs.push({id,path:'AR/figures/'+id+'.svg',optional:true});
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
    for (const dep of info.deps) {
      const target=path.resolve(path.dirname(file),'..',dep);
      files.push(read(path.relative(featureRoot,target).split(path.sep).join('/')));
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
    if (b.form==='mermaid' && mermaidBody(b.src).join('\n')!==b.body.join('\n'))
      throw new Error('图源与正文不一致 '+b.id);
  }
  return [...rows.values()];
}
