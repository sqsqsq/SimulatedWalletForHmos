/**
 * 正文的来源与材料贡献清单 —— 这份 story 据哪几份材料写成，哪一份还没在手里。
 *
 * 必需性只在这里判一次：起手预检与交付前的 check 读同一份结果。两处各判一次的话，
 * 同一份缺件会在一处说「本地单缺它正常」、在另一处说「它是必备来源」。
 */

import * as crypto from 'node:crypto';
import * as fs from 'node:fs';
import * as path from 'node:path';
import { isSystemRequirement, readText } from './context.mjs';
import { markdownLinks } from '../story-check.mjs';
import { appendixChapter, materialSubsectionName, normalizeHeading, parseDocument, subsectionSpan } from '../story-doc.mjs';
import { designSource, flowMaterials } from '../materials.mjs';
import { imagesIn } from '../figures.mjs';

/**
 * 某一类来源各自最新取得的版本 —— 取自材料索引 `materials.json` 的 `sources`，不按固定路径找文件。
 * 最新取得不等于设计已采用；读正文的地方按 `adoptedOf` 取本次采用的那一版。
 *
 * @returns {{source_id:string, kind:string, class:string, origin:object, version:number, original:object, readable:object|null}[]}
 */
export function latestOf(ctx, cls) {
  const m = readManifest({ srcDir: ctx.srcDir ?? path.join(ctx.featureRoot, 'AR', 'story-src') });
  if (!m || m === 'broken' || !Array.isArray(m.sources)) return [];
  return m.sources.filter(s => s?.class === cls && s.kind !== 'answer' && Array.isArray(s.versions) && s.versions.length)
    .map(s => ({ ...s.versions.at(-1), source_id: s.source_id, kind: s.kind, class: s.class, origin: s.origin ?? {} }));
}

/**
 * 某一类来源本次采用的版本：蓝图的需求条目采用了本需求的材料版本时，取其中这类来源被采用的那一版
 * （设计之后才取得的版本不算采用，没被采用的来源不列）；还没有可读的设计来源时取最新取得的版本。
 */
function adoptedOf(ctx, cls) {
  const designed = ctx.projectRoot && ctx.args?.feature && fs.existsSync(path.join(ctx.featureRoot, 'blueprint', 'component-blueprint.yaml'));
  const own = designed ? designSource(ctx).adopted?.own : null;
  if (!own) return latestOf(ctx, cls);
  const dirs = new Set(own.versions);
  const m = readManifest({ srcDir: ctx.srcDir ?? path.join(ctx.featureRoot, 'AR', 'story-src') });
  if (!m || m === 'broken' || !Array.isArray(m.sources)) return [];
  return m.sources.filter(s => s?.class === cls && s.kind !== 'answer' && Array.isArray(s.versions)).flatMap((s) => {
    const v = s.versions.findLast(x => dirs.has(String(x?.dir)));
    return v ? [{ ...v, source_id: s.source_id, kind: s.kind, class: s.class, origin: s.origin ?? {} }] : [];
  });
}

/**
 * 合同声明的每类来源，索引里有没有 —— **没有的也要带回来**。
 *
 * 读不到就静默跳过的话，一整类材料会凭空缺席而零信号：那一份的内容从头到尾
 * 没进过任何一条判据的视野，从起手到交付没有一处提过。
 *
 * @returns {{docs: object[], missing: object[]}}
 */
function scanSources(ctx) {
  const docs = [], missing = [];
  for (const [doc, decl] of Object.entries(ctx.contract.sources ?? {})) {
    const found = latestOf(ctx, doc).filter(v => v.readable?.path);
    for (const v of found) {
      const text = readText(path.join(ctx.featureRoot, ...v.readable.path.split('/')));
      if (text !== null) docs.push({ doc, rel: v.readable.path, text, kind: v.kind });
    }
    if (!found.length) missing.push({ doc, label: decl?.label ?? doc, systemRequired: decl?.required_for === 'system' });
  }
  return { docs, missing };
}

/** 缺失来源报成一句话。必备与可选两种措辞，降级的那几类带上「为什么不算缺」。 */
export function missingSourceLine(m) {
  return `${m.label}（${m.doc}）：材料索引里没有这一类来源`
    + (m.required
      ? '——它是必备来源，缺了这一轮的材料就不完整；系统单由取材命令取回 `inbox/<批次>/` 后导入，'
        + '本地单把文档放进 `inbox/` 归类导入'
      : `（${m.why ?? '可选来源'}，缺了是正常的）`);
}

/**
 * 合同声明的来源这一轮各自必不必需 —— **起手与交付前的 check 问的是同一份判定**。
 *
 * 两处各判一次，同一份缺件就会被说成两件事。需求系统给的那几类只对系统单必需：
 * 把本地单的产品需求判成缺件，作者除了造一份假的没有别的路。系统需求按编号认（`isSystemRequirement`）。
 *
 * @returns {{docs: object[], missing: object[], blocking: object[]}}
 */
export function sourceStatus(ctx) {
  const { docs, missing } = scanSources(ctx);
  const remote = isSystemRequirement(path.basename(ctx.featureRoot));
  const adjusted = missing.map(m => (remote && m.systemRequired
    ? { ...m, required: true }
    : { ...m, required: false, why: m.systemRequired ? '本地单没有需求系统给的这一类' : '可选来源' }));
  return { docs, missing: adjusted, blocking: adjusted.filter(m => m.required) };
}

/**
 * 材料索引（`AR/story-src/materials.json`）：来源版本、图片登记与派生的来源关系都在这里。
 *
 * 图片登记枚举材料版本里真实存在的图片文件，与谁给它写没写过 markdown 链接无关；
 * 同一张图出现在几处时按内容合并成一条，`paths` 列出全部落点——**图片的身份是它的内容，不是路径**。
 *
 * @returns {object | null | 'broken'}
 *   null = 没有索引（还没跑过 round）；'broken' = 索引坏了，两者不能混为一谈
 */
function scanPendingInbox(featureRoot, items) {
  const inbox = path.join(featureRoot, 'inbox');
  if (!fs.existsSync(inbox)) return [];
  const imported = new Map();
  for (const it of items ?? []) if (it.source?.inbox_path) imported.set(it.source.inbox_path, it.source.sha256);
  const pending = [];
  const walk = (dir) => {
    for (const e of fs.readdirSync(dir, { withFileTypes: true }).sort((a, b) => a.name.localeCompare(b.name))) {
      const full = path.join(dir, e.name);
      if (e.isDirectory()) { if (!(dir === inbox && e.name === 'review')) walk(full); continue; }
      if (!e.isFile() || e.name.startsWith('.') || e.name.toLowerCase() === 'readme.md') continue;
      const key = path.relative(inbox, full).split(path.sep).join('/');
      const sha = crypto.createHash('sha256').update(fs.readFileSync(full)).digest('hex');
      if (imported.get(key) !== sha) pending.push({ path: `inbox/${key}`, status: 'pending' });
    }
  };
  walk(inbox);
  return pending;
}

function normalizeManifest(m, featureRoot = null) {
  if (!m || typeof m !== 'object' || m.schema !== 1 || !Array.isArray(m.items)) return m;
  const sources = [], origins = [], files = [], byImgSha = new Map(), notes = m.notes ?? {};
  for (const it of m.items) {
    const hist = [...(it.history ?? []), it], versions = [];
    for (const h of hist) {
      const ver = h.version ?? it.version, origPath = h.source?.path ?? h.assets?.[0]?.path ?? null;
      const orig = origPath ? { path: origPath, sha256: h.source?.sha256 ?? h.assets?.[0]?.sha256 ?? h.sha256 } : null;
      const read = h.reading?.path ? { path: h.reading.path, sha256: h.reading.sha256 } : null;
      versions.push({ version: ver, dir: h.dir ?? it.dir, acquired_at: h.acquired_at ?? it.acquired_at ?? '', original: orig, readable: read, image_paths: (h.assets ?? []).map(a => a.path) });
      if (read?.path) files.push({ path: read.path, role: h.kind === 'answer' ? 'answer' : h.kind === 'meeting' ? 'raw' : 'text', sha256: read.sha256, source_id: it.id, kind: h.kind, dir: it.dir, version: ver });
      if (orig?.path) files.push({ path: orig.path, role: h.kind === 'answer' ? 'answer_record' : (read ? 'original' : 'image'), sha256: orig.sha256, source_id: it.id, kind: h.kind, dir: it.dir, version: ver });
      for (const a of h.assets ?? []) files.push({ path: a.path, role: a.role ?? 'image', sha256: a.sha256, source_id: it.id, kind: h.kind, dir: it.dir, version: ver });
      if (h.source?.inbox_path) files.push({ path: `inbox/${h.source.inbox_path}`, role: 'alias', sha256: h.source.sha256, source_id: it.id, kind: h.kind, dir: it.dir, version: ver, reference: read ?? orig });
    }
    sources.push({ source_id: it.id, kind: it.kind, class: it.class, origin: it.source ?? {}, versions });
    if (it.kind !== 'answer') {
      const readablePaths = it.adopted?.draft ? [it.adopted.draft] : (it.reading?.path ? [it.reading.path] : []);
      const imageOnly = !it.reading?.path && !it.adopted?.draft && it.assets?.length === 1 && it.source?.path === it.assets[0]?.path;
      if (!imageOnly) {
        origins.push({ path: it.source?.path ?? it.assets?.[0]?.path ?? '', kind: it.kind, class: it.class, source_id: it.id, version: it.version, sha256: it.source?.sha256 ?? it.sha256, readable_paths: readablePaths, image_paths: (it.assets ?? []).map(a => a.path) });
      }
      for (const a of it.assets ?? []) {
        if (!byImgSha.has(a.sha256)) byImgSha.set(a.sha256, new Set());
        byImgSha.get(a.sha256).add(a.path);
      }
    }
  }
  for (const [dp, d] of Object.entries(m.drafts ?? {})) {
    for (const v of d.versions ?? []) if (v.readable?.path) files.push({ path: v.readable.path, role: 'text', sha256: v.readable.sha256, source_id: `draft:${dp}`, kind: 'draft', version: v.version, components: v.components ?? [] });
    const last = d.versions?.at(-1);
    if (last?.readable?.path) files.push({ path: dp, role: 'text', sha256: last.current_sha256, source_id: `draft:${dp}`, kind: 'draft', version: last.version, components: last.components ?? [], reference: { path: last.readable.path, sha256: last.readable.sha256 } });
  }
  const materials = [...byImgSha.entries()].map(([sha256, pathsSet]) => ({ kind: 'image', sha256, paths: [...pathsSet].sort(), ...(notes[sha256] ?? {}) }));
  const inbox = featureRoot ? scanPendingInbox(featureRoot, m.items) : [];
  return { schema: 5, sources, origins, materials, inbox, files, drafts: m.drafts ?? {} };
}

export function readManifest(ctx) {
  if (!ctx.srcDir) return null;
  const text = readText(path.join(ctx.srcDir, 'materials.json'));
  if (text === null) return null;
  try { return normalizeManifest(JSON.parse(text.replace(/^\ufeff/, '')), ctx.featureRoot); } catch { return 'broken'; }
}

/** 材料清单登记过的路径（原件与它们的阅读稿）；清单不在或读不出时为空。 */
export function registeredPaths(ctx) {
  const m = readManifest(ctx);
  return m && m !== 'broken' ? [...(m.origins ?? []).map(o => o.path), ...(m.materials ?? []).flatMap(x => x.paths ?? [])] : [];
}

/**
 * 本轮的材料集合 —— 材料索引里各来源最新版本的原件与阅读稿、待导入的件与图片对象（registry 按磁盘现状派生）。
 * 作者材料表、审查任务与独立审查对象读同一份。
 *
 * 作者表不定义这个集合：漏写一行不能让那份原件从核对与审查里消失。原件三种来源：
 * 需求系统取得的（`system`）、本地提供的（`local`，只取图的原件阅读稿是它自己、`image_paths` 列抽出的图）、
 * 留存的会议版本（`meeting`）。图片按图片对象列（同一内容的几个落点是一条），形状判定用 `imagesIn`；
 * 还在收件箱里的件走待导入。
 *
 * @returns {{origins: object[]|null, pending: string[], images: object[], current?: Map<string,string>, gaps: string[]} | null}
 *   null = 还没有索引（没跑过 round）；`origins` 为 null 时索引在而读不出来源关系，原因在 `gaps` 第一条
 */
export function materialSet(ctx) {
  const data = readManifest(ctx);
  if (data === null) return null;
  const fix = '——这份索引由 `story_flow.py round` 按磁盘现状生成';
  const none = gap => ({ origins: null, pending: [], images: [], gaps: [gap] });
  if (data === 'broken') return none(`AR/story-src/materials.json：读不出材料索引${fix}`);
  if (data.schema !== 5 || !Array.isArray(data.origins) || !Array.isArray(data.inbox) || !Array.isArray(data.files)) {
    return none('AR/story-src/materials.json：不是本版材料索引（schema 5，版本关系登记在索引里、含 files 视图）'
      + `${fix}；旧版生成的需求本版不接续，另建新需求，这个目录原样保留`);
  }
  const pending = data.inbox.filter(s => s?.path).map(s => s.path);
  const { images, gap } = imagesIn(data);
  // 会换版的当前位置 → 此刻对应的稳定文件（相对需求目录）：给人读的是当前位置，设计采用记的是稳定文件
  const current = new Map(data.files.filter(r => r?.reference?.path).map(r => [r.path, r.reference.path]));
  const versionsBySource = new Map((data.sources ?? []).map(s => [s.source_id, s.versions ?? []]));
  const fileSha = new Map(data.files.filter(r => r?.path && r?.sha256).map(r => [r.path, r.sha256]));
  return { origins: data.origins, pending, images, current, versionsBySource, fileSha, drafts: data.drafts ?? {}, gaps: gap ? [gap] : [] };
}

const normSha = s => String(s ?? '').replace(/^sha256:/, '');

/** 蓝图对本需求原生采用的来源身份：采用版本、采用路径与组件键集；无蓝图时为空。 */
function adoptedState(ctx) {
  const own = ctx.projectRoot && ctx.args?.feature && fs.existsSync(path.join(ctx.featureRoot, 'blueprint', 'component-blueprint.yaml')) ? designSource(ctx).adopted?.own : null;
  const cited = new Map(), paths = new Set(), keys = new Set(), prefix = own?.root ? `${own.root}/` : '';
  for (const f of own?.files ?? []) {
    if (f.source_id && f.version !== undefined) { cited.set(f.source_id, new Set([...(cited.get(f.source_id) ?? []), f.version])); keys.add(`${f.source_id}@${f.version}`); }
    if (f.path) paths.add(prefix && f.path.startsWith(prefix) ? f.path.slice(prefix.length) : f.path);
  }
  return { own, cited, paths, keys };
}

/** 与 (sid, ver) 精确匹配的聚合固定阅读稿路径：须本身在采用路径内，或其全部组件均在允许集合中（不认只共享一个组件的异版聚合）。 */
const draftReadables = (set, sid, ver, allowedKeys, adoptedPaths = null) => Object.values(set?.drafts ?? {})
  .flatMap(d => d?.versions ?? [])
  .filter(dv => dv?.readable?.path && (dv.components ?? []).includes(`${sid}@${ver}`) && (adoptedPaths?.has(dv.readable.path) || (dv.components?.length && allowedKeys && dv.components.every(c => allowedKeys.has(c)))))
  .map(dv => dv.readable.path);

/** 相对 story 的 markdown 链接串：带空格或括号的路径用 `<…>` 包起来，照抄即可。 */
function mdLink(rel) {
  const to = relFromStory(rel);
  const name = String(rel).split('/').pop();
  return `[${name}](${/[\s()]/.test(to) ? `<${to}>` : to})`;
}

/**
 * 来源集合按阅读稿分组渲染 —— 作者任务包与读者审查任务读同一份。
 *
 * 一组是作者表的一行候选：一份阅读稿，列齐合成它的全部原件与各自的内容摘要；
 * 版本有版号或会议版本时作者写那个，没有就写摘要。链接串相对 story，可以直接粘。
 */
export function originRows(ctx, { audience = 'author' } = {}) {
  const set = materialSet(ctx);
  if (set === null) return ['还没有材料索引 `AR/story-src/materials.json`——先跑 `story_flow.py round`。'];
  if (set.origins === null) return [`**输入有缺口**：${set.gaps[0]}。`];
  const groups = new Map();
  for (const o of set.origins) {
    const key = (o.readable_paths ?? []).join('、') || o.path;
    if (!groups.has(key)) groups.set(key, { readable: o.readable_paths ?? [], items: [] });
    groups.get(key).items.push(o);
  }
  const KIND = { system: '需求系统取得', local: '本地提供', meeting: '会议留存版本' };
  const digest = o => String(o.sha256 ?? '').replace(/^sha256:/, '').slice(0, 8);
  const version = o => (o.version ? `v${o.version}，` : '');
  // 设计开始之后：同一来源取得的最新版与设计引证的版本各说各的，不让最新行冒充设计采用
  const { own, cited, paths: adoptedPaths, keys: adoptedKeys } = adoptedState(ctx);
  const latestKeys = new Set(set.origins.filter(o => o.source_id && o.version !== undefined).map(o => `${o.source_id}@${o.version}`));
  const reader = audience === 'reader';
  const use = (o) => {
    if (!own || !o.source_id) return '';
    const v = cited.get(o.source_id);
    if (!v) return reader ? '；未采用库存（按本稿疑点回查）' : '；设计未见引用';
    if (v.has(o.version)) return '';
    return `；设计采用 ${[...v].sort().map(x => `v${x}`).join('、')}，取得的 v${o.version} 未采用`
      + (reader ? '（按本稿疑点或冲突回查）' : '——贡献列写明采用哪一版、为什么不用新版');
  };
  const diskSha = (rel) => { const b = readBytes(path.join(ctx.featureRoot, ...String(rel).split('/'))); return b ? crypto.createHash('sha256').update(b).digest('hex') : null; };
  const rows = [...groups.values()].map((g) => {
    const pictures = g.items.flatMap(o => o.image_paths ?? []);
    if (pictures.length) {
      // 只取图的原件：一份原件一行，材料列与来源列都指它自己；图不逐张成行，说明与取舍见图片登记
      return `- 原件 ${g.items.map(o => `\`${mdLink(o.path)}\`（${version(o)}摘要 ${digest(o)}）`).join('、')}只取图，正文不作依据（导入时判定它的正文已由别的有效材料承接，依据在初析的来源初筛）：`
        + `抽出 ${pictures.length} 张（${pictures.map(p => p.split('/').pop()).join('、')}），`
        + (reader ? '已用图核正文承接，未用图仅按疑点回查' : '用了哪几张、不用的理由见图片登记；贡献写采用了哪些视觉信息，全部不用也写理由');
    }
    const validFixed = (p, expectSha) => {
      if (!p) return false;
      const got = diskSha(p);
      if (!got) return false;
      const want = normSha(expectSha) || normSha(set.fileSha?.get(p));
      return !want || got === want;
    };
    const frozen = [...new Set(g.items.flatMap((o) => {
      if (own && !cited.has(o.source_id)) return [];
      const vers = own ? [...cited.get(o.source_id)] : [o.version];
      const allowed = own ? adoptedKeys : latestKeys;
      return vers.flatMap((ver) => {
        const v = set.versionsBySource?.get(o.source_id)?.find(x => x.version === ver);
        const drafts = draftReadables(set, o.source_id, ver, allowed, own ? adoptedPaths : null)
          .filter(p => validFixed(p, Object.values(set.drafts ?? {}).flatMap(d => d?.versions ?? []).find(dv => dv?.readable?.path === p)?.readable?.sha256));
        const single = v?.readable?.path && !set.drafts?.[v.readable.path] && validFixed(v.readable.path, v.readable.sha256) ? [v.readable.path] : [];
        return [...drafts, ...single];
      });
    }))].filter(p => !g.readable.includes(p));
    const head = frozen.length
      ? `本轮采用固定稿 ${frozen.map(p => `\`${mdLink(p)}\``).join('、')}${g.readable.length ? `（当前导航，随版本变化：${g.readable.map(r => `\`${mdLink(r)}\``).join('、')}）` : ''}`
      : `阅读稿 ${g.readable.map(r => `\`${mdLink(r)}\``).join('、') || '（读不到）'}`;
    const srcItems = g.items.flatMap((o) => {
      const vers = own && cited.has(o.source_id) ? [...cited.get(o.source_id)] : [o.version];
      const allV = set.versionsBySource?.get(o.source_id) ?? [];
      return vers.map((ver) => {
        const v = allV.find(x => x.version === ver);
        const origPath = v?.original?.path || o.path;
        const dgt = normSha(v?.original?.sha256 || o.sha256)?.slice(0, 12) || digest(o);
        return `\`${mdLink(origPath)}\`（${KIND[o.kind] ?? o.kind}，${ver !== undefined ? `v${ver}，` : version(o)}摘要 ${dgt}${use(o)}）`;
      });
    });
    return `- ${head} ← 来源 ${srcItems.join('、')}`;
  });
  if (!rows.length) rows.push('- （本轮没有可采用的正文来源）');
  for (const rel of set.pending) rows.push(`- **还没导入**：\`${rel}\`——先按来源导入规则导入，作者表写一行替代不了导入`);
  return rows;
}

/**
 * 一次系统取材的落点：收件箱下按取材时刻起名的批次目录。对接层把取回的正文与批次回执写在这里，导入时按回执认来源。
 */
export function fetchBatchDir(featureRoot) {
  const d = new Date();
  const pad = n => String(n).padStart(2, '0');
  const stamp = `${d.getFullYear()}${pad(d.getMonth() + 1)}${pad(d.getDate())}-${pad(d.getHours())}${pad(d.getMinutes())}${pad(d.getSeconds())}`;
  return path.join(featureRoot, 'inbox', `fetch-${stamp}`);
}

export function relFromFeature(ctx, target) {
  return path.relative(ctx.featureRoot, target).split(path.sep).join('/');
}

/** posix 风格拼接并规范化（`..` 逐段回退），跨平台一致。 */
export function joinPosix(base, ref) {
  const parts = String(base ?? '').split('/').filter(p => p && p !== '.');
  for (const seg of String(ref ?? '').split(/[\\/]/)) {
    if (seg === '..') { parts.pop(); continue; }
    if (!seg || seg === '.') continue;
    parts.push(seg);
  }
  return parts.join('/');
}

/**
 * 本次采用的上游原件正文（产品需求、系统设计、开发需求各类来源采用版本的阅读稿）。材料版本导入后不改，按原处读。
 * 判一个编号是不是上游自己的编号时用它。
 */
export function adoptedUpstreamTexts(ctx) {
  return Object.keys(ctx.contract.sources ?? {}).flatMap(cls => adoptedOf(ctx, cls))
    .map(v => v.readable?.path).filter(Boolean).map(rel => readText(path.join(ctx.featureRoot, ...rel.split('/'))))
    .filter(t => typeof t === 'string');
}

/**
 * 带图的上游文档在本次采用的版本：写作设计登记「承接上游图：<名> §<节> #<第几张>」时，名就是这里的标签。
 * 取系统设计来源采用版本的阅读稿；蓝图里的图由设计来源给出，不在这里。
 *
 * @returns {[string, string, string][]} [标签, 正文, 阅读稿位置（相对需求目录）]
 */
export function upstreamDocs(ctx) {
  return adoptedOf(ctx, 'SR').filter(v => v.readable?.path).map((v) => {
    const text = readText(path.join(ctx.featureRoot, ...v.readable.path.split('/')));
    return text === null ? null : ['SR', text, v.readable.path];
  }).filter(Boolean);
}

/**
 * 把材料清单那一节里的 markdown 链接换成一个占位词，再交给仓内路径与文档坐标扫描。
 *
 * **原文链接是仓内路径唯一允许出现的位置**：归档件的读者打不开这个仓，但他要能
 * 据这一行把那份材料找出来——链接是「据哪几份材料写成」这件事唯一可核的形态。
 * 豁免范围只到这一节的链接语法：同一行链接之外的文字照扫，别的章节照扫。
 */
export function redactMaterialLinks(storyText, ctx) {
  const appendix = appendixChapter(ctx.contract);
  const name = materialSubsectionName(ctx.contract);
  if (!appendix || !name) return storyText;
  const span = subsectionSpan(storyText, appendix.title, name);
  if (!span) return storyText;
  const lines = String(storyText).split(/\r?\n/);
  for (let i = span.start; i < span.end && i < lines.length; i++) {
    const { links } = markdownLinks(lines[i]);
    for (const l of [...links].reverse()) lines[i] = lines[i].slice(0, l.start) + '原文链接' + lines[i].slice(l.end);
  }
  return lines.join('\n');
}

/**
 * 材料现在能不能起稿 —— **事实由 story_flow 的材料链给，这里只消费**。
 *
 * 两件事都要看：`pending` 是来源收件箱里还没导入的件，`changed` 是磁盘与本轮登记的
 * 基准不同。只认后者的话，`round` 一登记新基准它就归假，而那份原件仍躺在收件箱里——
 * 起手照过，而成文据以写的材料少一份，此后没有任何判据会提到它。
 *
 * 拦的理由用 status 给的那句话：处置写在流程那一侧，这里再写一遍迟早与它分叉。
 *
 * @returns {string|null} 不能起手的原因（含处置）；null = 材料就位
 */
export function materialsNotReady(ctx) {
  const { data, error } = flowMaterials(ctx);
  if (error) {
    return `\`story_flow.py status\` 跑不通（${error}）——原件导没导、材料变没变由 story_flow 的材料链`
      + '按磁盘现状答，起骨架前读它的结论'
      + '（`story_flow.py status --feature <名> --project-root <工程根>`）';
  }
  const state = data?.material_state ?? null;
  if (!state) return null;        // 没有轮次：基准不符由上面的清单判据报
  if (!state.pending.length && !state.changed) return null;
  const what = [state.pending.length ? `收件箱里还有没导入的 ${state.pending.join('、')}` : '',
    state.changed ? '材料与本轮登记的不是同一批' : ''].filter(Boolean).join('；');
  return `${what}——当前该做的动作由 \`story_flow.py status --feature <名> --project-root <工程根>\` 按材料链给出`;
}

/**
 * 合同声明的来源在不在 —— 必备缺了拦，可选缺了记一笔。
 *
 * 声明的来源压根不在是隐蔽的：那一份材料的内容从头到尾没进过任何一条判据的视野，
 * 门禁却全绿。
 */
export function sourceProblems(ctx) {
  const problems = [];
  const notes = [];
  // ⓪a 合同声明的来源都在
  //
  // 声明的来源压根不在是隐蔽的：那一份材料的内容从头到尾没进过任何一条判据的视野，
  // 门禁却全绿。必需性与起手用**同一份判定**（`sourceStatus`：远程单/本地单、可选来源
  // 都按那里分）——两处各判一次的话，同一份缺件在起手说「本地单缺它正常」、
  // 在这里说「它是必备来源」，作者只能挑一句信。
  // **必备缺了拦**：归档件的依据缺了一块，评审者无从复核；可选缺了记一笔。
  const { missing, blocking } = sourceStatus(ctx);
  for (const m of blocking) {
    problems.push(`${missingSourceLine(m)}；`
      + '必需性按合同 sources 的 required 与单据来源判（本地单不要求需求系统给的 PRD、SE）');
  }
  for (const m of missing.filter(x => !x.required)) notes.push(missingSourceLine(m));
  return { problems, notes };
}


const readBytes = (abs) => { try { return fs.readFileSync(abs); } catch { return null; } };

/** 附录·材料清单那张表的表头：章节合同附录投影里这一节登记的 `table`，脚本不留字面。 */
function materialTableHeader(contract) {
  const name = materialSubsectionName(contract);
  const raw = appendixChapter(contract)?.projection?.sections?.[name ?? '']?.table;
  return raw ? String(raw).split('|').map(h => h.trim()) : null;
}

/**
 * 材料清单那一节：一张「材料 | 来源 | 贡献」表，链接点得开，来源与 `origins` 对得上。
 *
 * 机器只核身份与覆盖：漏了哪份原件、哪份原件写了两行、列了集合外的东西（生成件、没导入的原件、图）、
 * 链接指不到文件、材料列不是这几份原件的阅读稿。贡献写得真不真、采用版本对不对、该不该采用，
 * 归独立审查——机械覆盖通过不等于忠实。问题一次列全。
 */
export function materialListProblems(ctx, storyText) {
  const problems = [];
  const notes = [];
  const appendix = appendixChapter(ctx.contract);
  const name = materialSubsectionName(ctx.contract);
  const span = appendix && name ? subsectionSpan(storyText, appendix.title, name) : null;
  if (!span) return { problems, notes };
  const where = `「${appendix.title}·${name}」`;
  const header = materialTableHeader(ctx.contract);
  if (!header) {
    problems.push(`章节合同附录投影没登记「${name}」的表头（projection.sections.${name}.table）——这张表按合同登记的列核，维护者补合同`);
    return { problems, notes };
  }
  const lines = storyText.split(/\r?\n/).slice(span.start, span.end);
  const doc = parseDocument(lines.join('\n'));
  const lineNo = i => span.start + 1 + i;
  const tables = doc.tables.filter(t => t.header.map(normalizeHeading).join('|') === header.map(normalizeHeading).join('|'));
  const inTable = new Set(tables.flatMap(t => Array.from({ length: t.rows.length + 2 }, (_, k) => t.line + k)));
  if (tables.length !== 1) {
    problems.push(`${where}：要${tables.length ? '只有' : ''}一张表头为「${header.join(' | ')}」的表（现在 ${tables.length} 张）`
      + '——一行一份阅读稿：材料列写名称与阅读稿链接，来源列列齐它的全部原件链接与采用版本，贡献列写采用了什么、未采用写原因');
  }
  lines.forEach((line, i) => {
    if (inTable.has(i) || doc.fenced.has(i) || !markdownLinks(line).links.length) return;
    problems.push(`${where}第 ${lineNo(i)} 行：表外有链接——材料与来源只写在「${header.join(' | ')}」表里，列表写法已退出`);
  });

  const set = materialSet(ctx);
  const gap = set && set.origins === null ? set.gaps[0] : null;
  if (set === null) notes.push('AR/story-src/materials.json：不在，来源覆盖未核——这份索引由 `story_flow.py round` 生成');
  if (gap) problems.push(`${gap}；${where}的来源覆盖按它核`);
  const { own, cited, paths: adoptedPaths, keys: adoptedKeys } = adoptedState(ctx);
  const latestKeys = new Set((set?.origins ?? []).filter(o => o.source_id && o.version !== undefined).map(o => `${o.source_id}@${o.version}`));
  const origins = new Map();
  const addOrig = (p, rec) => {
    if (!p) return;
    const list = origins.get(p) ?? [];
    if (!list.some(x => x.origin.source_id === rec.origin.source_id && x.version === rec.version)) list.push(rec);
    origins.set(p, list);
  };
  for (const o of set?.origins ?? []) {
    const allV = set?.versionsBySource?.get(o.source_id) ?? [];
    const curV = allV.find(x => x.version === o.version);
    const curOrig = curV?.original?.path;
    addOrig(o.path, { origin: o, version: o.version, origSha: normSha(curV?.original?.sha256 || o.sha256), checkPath: curOrig && curOrig !== o.path ? curOrig : o.path });
    for (const v of allV) {
      if (v?.original?.path) addOrig(v.original.path, { origin: o, version: v.version, origSha: normSha(v.original.sha256 || (v.version === o.version ? o.sha256 : '')), checkPath: v.original.path });
    }
  }
  const shaOf = (rel) => { const b = readBytes(path.join(ctx.featureRoot, ...String(rel).split('/'))); return b ? crypto.createHash('sha256').update(b).digest('hex') : normSha(set?.fileSha?.get(rel)); };
  const pending = new Set(set?.pending ?? []);
  const generated = new Set([relFromFeature(ctx, ctx.storyPath)]);
  const srcDir = ctx.srcDir ? `${relFromFeature(ctx, ctx.srcDir)}/` : null;
  const storyDir = path.dirname(relFromFeature(ctx, ctx.storyPath));
  const fromDir = path.dirname(ctx.storyPath);
  const rowsOf = new Map();

  const table = tables[0];
  (table?.rows ?? []).forEach((cells, r) => {
    const at = `${where}第 ${lineNo(table.line + 2 + r)} 行`;
    if (cells.length !== header.length) {
      problems.push(`${at}：${cells.length} 格，表头是 ${header.length} 列——格里的竖线写成 \`\\|\``);
      return;
    }
    const cell = k => markdownLinks(cells[k]);
    const [mat, src] = [cell(0), cell(1)];
    for (const b of [...mat.bad, ...src.bad]) {
      problems.push(`${at}：链接写法解析不了（${b.text}）——带空格或括号的路径写成 \`[名称](<路径>)\``);
    }
    if (!mat.links.length) problems.push(`${at}：材料列没有阅读稿链接`);
    if (!src.links.length) problems.push(`${at}：来源列没有原件链接`);
    if (!cells[2].replace(/\{\{[^}]*\}\}/g, '').trim()) problems.push(`${at}：贡献列是空的——写采用了什么，未采用写原因`);
    const resolve = (l) => {
      let rel;
      try { rel = joinPosix(storyDir, decodeURI(l.target)); } catch { rel = joinPosix(storyDir, l.target); }
      if (/^(https?:|mailto:)/i.test(l.target)) return null;
      if (!fs.existsSync(path.resolve(fromDir, l.target)) && !fs.existsSync(path.join(ctx.featureRoot, rel))) {
        problems.push(`${at}：链接点不开，${l.target} 解析不到文件——链接按 ${relFromFeature(ctx, ctx.storyPath)} 所在目录解析`);
        return null;
      }
      return rel;
    };
    const readable = new Set(), fixedReadable = new Set(), fixedExpectSha = new Map(), readableShas = new Set(), rowKeys = new Set();
    const diskSha = (rel) => { const b = readBytes(path.join(ctx.featureRoot, ...String(rel).split('/'))); return b ? crypto.createHash('sha256').update(b).digest('hex') : null; };
    const multiCompTarget = (p) => (set?.drafts?.[p]?.versions ?? []).some(dv => (dv?.components?.length ?? 0) > 1);
    const floatingDraftTarget = (p) => multiCompTarget(p) || (set?.drafts?.[p]?.versions?.length ?? 0) > 1;
    const allow = (p, { fixed = false, expectSha = '' } = {}) => {
      if (!p) return;
      readable.add(p);
      const want = normSha(expectSha) || normSha(set?.fileSha?.get(p));
      if (fixed && !floatingDraftTarget(p)) {
        fixedReadable.add(p);
        if (want && !fixedExpectSha.has(p)) fixedExpectSha.set(p, want);
      }
      const s = want || shaOf(p);
      if (s) readableShas.add(s);
    };
    for (const l of src.links) {
      const rel = resolve(l);
      if (!rel || !set || gap) continue;
      if (l.image || /\.(png|jpe?g|webp|bmp|gif|svg)$/i.test(rel)) {
        problems.push(`${at}：来源列放了图 ${rel}——图不进这张表，图的说明与不用的理由走图片登记`);
      } else if (origins.has(rel)) {
        const cands = origins.get(rel), actualSha = diskSha(rel);
        const matched = cands.filter(c => {
          const s = c.checkPath === rel ? actualSha : diskSha(c.checkPath);
          if (!s) return false;
          if (c.origSha && !s.startsWith(c.origSha)) return false;
          if (c.checkPath !== rel && c.origSha && (!actualSha || !actualSha.startsWith(c.origSha))) return false;
          return true;
        });
        if (!matched.length) {
          const c0 = cands[0], fixedSha = c0.checkPath === rel ? actualSha : diskSha(c0.checkPath);
          const wantDesc = cands.map(c => `${c.origin.source_id}@${c.version}:${c.origSha.slice(0, 12)}`).join('、');
          if (!fixedSha) {
            problems.push(`${at}：来源固定原件 ${c0.checkPath}（${wantDesc}）缺失，不能由可变别名 ${rel} 替代——由导入或版本原件所有者恢复固定原件`);
          } else if (c0.origSha && !fixedSha.startsWith(c0.origSha)) {
            problems.push(`${at}：来源原件 ${c0.checkPath} 的实际字节与登记摘要不一致（登记 ${wantDesc}，当前 ${fixedSha.slice(0, 12)}）——由导入或版本原件所有者恢复`);
          } else {
            problems.push(`${at}：可变别名 ${rel} 已漂移（登记 ${wantDesc}，别名当前 ${(actualSha || '缺失').slice(0, 12)}），请改链或恢复固定原件 ${c0.checkPath}`);
          }
        }
        for (const { origin, version } of matched) {
          if (!rowsOf.has(origin.path)) rowsOf.set(origin.path, []);
          rowsOf.get(origin.path).push(at);
          const allVers = set.versionsBySource?.get(origin.source_id) ?? [];
          rowKeys.add(`${origin.source_id}@${version}`);
          const v = allVers.find(x => x.version === version), vSha = normSha(v?.readable?.sha256 || v?.original?.sha256);
          if (vSha && !multiCompTarget(v?.readable?.path)) readableShas.add(vSha);
          for (const [p, pSha] of [[v?.readable?.path, v?.readable?.sha256], [v?.original?.path, v?.original?.sha256]]) {
            if (p && !multiCompTarget(p) && !(set.current?.has(p) && vSha && shaOf(p) !== vSha)) allow(p, { fixed: !floatingDraftTarget(p), expectSha: pSha || vSha });
          }
          if (!v && version === origin.version) allow(origin.path, { fixed: !floatingDraftTarget(origin.path), expectSha: origin.sha256 });
          // 稳定单源原件本身可读（非浮动多版/合成目标且当前字节等于原件摘要）：沿原路径过
          if (rel === origin.path && !floatingDraftTarget(origin.path) && (origin.kind === 'direct' || origin.kind === 'meeting'
              || Boolean((origin.image_paths ?? []).length) || /\.(md|markdown|txt)$/i.test(origin.path))) {
            const oSha = normSha(origin.sha256);
            if (!oSha || actualSha?.startsWith(oSha)) allow(origin.path, { fixed: true, expectSha: oSha });
          }
          for (const x of origin.readable_paths ?? []) {
            if (!multiCompTarget(x) && (!allVers.length || origin.kind === 'meeting' || (readableShas.size && readableShas.has(shaOf(x))))) {
              allow(x, { fixed: !floatingDraftTarget(x) });
            }
          }
        }
      } else if (pending.has(rel)) problems.push(`${at}：${rel} 还在收件箱、没导入——先导入，作者表写一行替代不了导入`);
      else if (generated.has(rel) || (srcDir && rel.startsWith(srcDir))) problems.push(`${at}：${rel} 是本轮生成件，不是来源——来源列只收 materials.json 的 origins`);
      else problems.push(`${at}：${rel} 不在本轮来源集合里——来源列只收 materials.json 的 origins（各来源最新版本的原件：需求系统取得、本地提供、会议留存）`);
    }
    const compOk = c => { const sid = c.slice(0, c.lastIndexOf('@')); return own && cited.has(sid) ? adoptedKeys.has(c) : latestKeys.has(c); };
    const draftOk = dv => Boolean(dv?.readable?.path && dv.components?.length && dv.components.every(c => rowKeys.has(c)) && ((own && adoptedPaths.has(dv.readable.path)) || dv.components.every(compOk)));
    const draftByFixed = new Map(), draftLatest = new Map();
    for (const [targetPath, d] of Object.entries(set?.drafts ?? {})) {
      const vers = d?.versions ?? [], latest = vers.at(-1);
      for (const dv of vers) { if (dv?.readable?.path) draftByFixed.set(dv.readable.path, dv); if (draftOk(dv)) allow(dv.readable.path, { fixed: true, expectSha: dv.readable.sha256 }); }
      if (latest) { draftLatest.set(targetPath, latest); if (draftOk(latest) && (!latest.current_sha256 || shaOf(targetPath) === normSha(latest.current_sha256))) allow(targetPath, { fixed: !floatingDraftTarget(targetPath) }); }
    }
    let hasFixed = false, matErr = false;
    for (const l of mat.links) {
      const rel = resolve(l), fixedDv = rel && draftByFixed.get(rel), latestDv = rel && !fixedDv ? draftLatest.get(rel) : null, regDv = fixedDv ?? latestDv;
      const expectSha = fixedDv ? normSha(fixedDv.readable?.sha256) : fixedExpectSha.get(rel) ?? '';
      const gotSha = rel ? diskSha(rel) : null;
      const drifted = Boolean(expectSha && gotSha && gotSha !== expectSha);
      const ok = !drifted && (fixedDv ? draftOk(fixedDv) : latestDv ? draftOk(latestDv) && (!latestDv.current_sha256 || shaOf(rel) === normSha(latestDv.current_sha256)) : readable.has(rel) || Boolean(readableShas.size && readableShas.has(shaOf(rel))));
      if (drifted) {
        matErr = true;
        problems.push(`${at}：固定阅读件 ${rel} 的实际字节与登记摘要不一致——由导入或版本原件所有者恢复`);
      } else if (rel && (readable.size || rowKeys.size) && !ok) {
        matErr = true;
        problems.push(`${at}：材料列链到 ${rel}，不是来源列那几份原件的阅读稿${regDv && (regDv.components ?? []).some(c => !rowKeys.has(c)) ? `（合成稿登记组件 ${regDv.components.join('、')}，本行来源列缺少 ${regDv.components.filter(c => !rowKeys.has(c)).join('、')}）` : `（本轮对应版本：${[...fixedReadable, ...readable].filter((v, i, a) => a.indexOf(v) === i).join('、') || '无'}）`}`);
      } else if (rel && (fixedDv || fixedReadable.has(rel))) {
        hasFixed = true;
      }
    }
    if (mat.links.length && !matErr && set && !gap && (fixedReadable.size || rowKeys.size) && !hasFixed) {
      const choices = [...fixedReadable].filter(p => !fixedExpectSha.get(p) || diskSha(p) === fixedExpectSha.get(p));
      problems.push(`${at}：材料列缺少可直达的固定阅读件入口（仅写了随版本变化的当前导航或同字节别名）——至少保留一条直达固定阅读件的链接`
        + `${choices.length ? `（可替换为：${choices.map(p => mdLink(p)).join('、')}）` : ''}；当前导航可并列附注并标明随版本变化`);
    }
  });
  for (const [rel, ats] of rowsOf) {
    if (ats.length > 1) problems.push(`${where}：原件 ${rel} 写在了 ${ats.length} 行（${ats.join('、')}）——一份原件只在它的阅读稿那一行出现`);
  }
  for (const o of set?.origins ?? []) {
    if (!rowsOf.has(o.path)) {
      problems.push(`${where}：少了来源 ${o.path}（阅读稿 ${(o.readable_paths ?? []).join('、')}）`
        + '——集合按 materials.json 的 origins 核，任务包「材料与来源」一节逐份列着');
    }
  }
  return { problems, notes };
}

/**
 * 需求目录下的相对路径 → **相对 story.md** 的路径。
 *
 * story.md 在 `AR/` 下，而索引记的是相对需求目录的路径（`RR/prd.md`、`inbox/x.docx`、
 * `assets/<目录>/x.png`）。差这一层，链接就点不开、图就断链——落盘后 `check` 会逐条报，
 * 而那几条本可以不发生：串是脚本给作者的，算对是脚本的事。
 */
export function relFromStory(rel) {
  return path.posix.relative('AR', String(rel ?? '').split(path.sep).join('/'));
}
