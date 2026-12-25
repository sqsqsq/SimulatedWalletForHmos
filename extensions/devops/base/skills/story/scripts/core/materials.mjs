/** 材料唯一写入者：收件箱导入、版本登记、会议更正、撤件与 `--scope` 公开单模式材料信封物化。 */
import * as fs from 'node:fs';
import * as path from 'node:path';
import { spawnSync } from 'node:child_process';
import { markdownLinks } from '../../../../hooks/shared/markdown-links.mjs';
import { featureRoot as resolveFeatureRoot } from '../../../../hooks/shared/feature-paths.mjs';
import {
  atomicWriteJson, canonicalJson, isReadableUtf8Text, readJsonOrNull, relDisplay,
  resolveAuthorizedPath, sha256Hex,
} from '../../../../hooks/shared/paths.mjs';
import {
  buildInventory, CLASSES, DIRECT, DRAFT_CLS, droppedImages, entryKey, GEN_MARK, IMG_EXTS, itemKey, MD_EXTS, MaterialError, SYS_ROLES,
  cmpStr, computeMaterialBasisFromDoc, demote, derivedName, fileDigest, isTextUtf8,
  describeInventory, inventoryDigest, keptPath, nowIso, posix, readMaterialManifest, readPath, relinkMd, reroot, runDocxSvg,
  safeLabel, scanInbox, storedName, usedByDefault, writeOnce,
} from './material-inventory.mjs';
import { readVerifiedBatchReceipt } from './material-batch.mjs';

function uniqueLabel(items, id, base, planned) {
  const existing = items.find(it => it.id === id);
  if (existing?.label) return existing.label;
  if (planned.has(id)) return planned.get(id);
  const label = safeLabel(base), taken = new Set(items.filter(it => it.id !== id && it.label).map(it => it.label.toLowerCase()));
  for (const v of planned.values()) taken.add(v.toLowerCase());
  for (const t of Object.keys(DRAFT_CLS)) taken.add(`${safeLabel(path.posix.basename(t, '.md'))}-聚合`.toLowerCase());
  const chosen = taken.has(label.toLowerCase()) ? `${label}-${sha256Hex(id).slice(0, 6)}` : label;
  planned.set(id, chosen);
  return chosen;
}

function inspectMeetingDir(featureDir, folderRel, sha) {
  const folder = path.join(featureDir, ...folderRel.split('/'));
  const metaPath = path.join(folder, 'source.json');
  if (!fs.existsSync(metaPath)) return { exists: false, folder, metaPath, needConvert: true, missingAssets: [] };
  const meta = JSON.parse(fs.readFileSync(metaPath, 'utf-8'));
  if (meta.sha256 !== sha) throw new MaterialError(`会议版本目录 ${folderRel} 已被不同字节占用`);
  const origDiskSha = fileDigest(path.join(folder, 'original.docx'));
  if (origDiskSha && origDiskSha !== sha) throw new MaterialError(`会议原件 ${folderRel}/original.docx 已被改写，保留原件与纠偏依据，不能原样复用`);
  const rawDiskSha = fileDigest(path.join(folder, 'raw.md'));
  if (rawDiskSha && rawDiskSha !== meta.text_sha256) throw new MaterialError(`会议原文 ${folderRel}/raw.md 已被改写，保留原件与纠偏依据，不能原样复用`);
  const missingAssets = [];
  for (const a of meta.assets ?? []) {
    const aSha = fileDigest(path.join(featureDir, ...a.path.split('/')));
    if (aSha && aSha !== a.sha256) throw new MaterialError(`会议媒体 ${a.path} 已被改写，保留原件与纠偏依据，不能原样复用`);
    if (!aSha) missingAssets.push(a);
  }
  return { exists: true, folder, metaPath, meta, origDiskSha, rawDiskSha, missingAssets, needConvert: !origDiskSha || !rawDiskSha || missingAssets.length > 0 };
}

function verifyMeetingRebuild(folderRel, info, conv) {
  const text = conv.text.endsWith('\n') ? conv.text : `${conv.text}\n`;
  if (!info.rawDiskSha && sha256Hex(text) !== info.meta.text_sha256) {
    throw new MaterialError(`会议原文 ${folderRel}/raw.md 重建后字节与登记摘要不符，保留原件与纠偏依据，不将旧摘要附到新文本`);
  }
  const mediaMap = new Map(Object.entries(conv.media_base64 ?? {}).map(([n, b]) => [`${folderRel}/media/${n}`, Buffer.from(b, 'base64')]));
  for (const a of info.missingAssets) {
    const mBuf = mediaMap.get(a.path);
    if (!mBuf || sha256Hex(mBuf) !== a.sha256) throw new MaterialError(`会议媒体 ${a.path} 无法还原为登记字节，保留原件与纠偏依据`);
  }
  return { text, mediaMap };
}

function saveMeetingVersion(featureDir, srcPath, key, { preConverted = null } = {}) {
  const blob = fs.readFileSync(srcPath), sha = sha256Hex(blob);
  const folderRel = `AR/story-src/meetings/${derivedName(key)}/${sha.slice(0, 8)}`;
  const info = inspectMeetingDir(featureDir, folderRel, sha);
  if (info.exists) {
    if (!info.needConvert) {
      return { folderRel, sha, rawRel: `${folderRel}/raw.md`, rawSha: info.meta.text_sha256, origRel: `${folderRel}/original.docx`, assets: info.meta.assets ?? [], reused: true };
    }
    const res = preConverted ?? runDocxSvg(['--convert', info.origDiskSha ? path.join(info.folder, 'original.docx') : srcPath, '--asset-ref', 'media']);
    const { text, mediaMap } = verifyMeetingRebuild(folderRel, info, res);
    if (!info.origDiskSha) writeOnce(featureDir, `${folderRel}/original.docx`, blob);
    if (!info.rawDiskSha) writeOnce(featureDir, `${folderRel}/raw.md`, Buffer.from(text, 'utf-8'));
    for (const a of info.missingAssets) writeOnce(featureDir, a.path, mediaMap.get(a.path));
    return { folderRel, sha, rawRel: `${folderRel}/raw.md`, rawSha: info.meta.text_sha256, origRel: `${folderRel}/original.docx`, assets: info.meta.assets ?? [], reused: true, repaired: true };
  }
  const res = preConverted ?? runDocxSvg(['--convert', srcPath, '--asset-ref', 'media']), text = res.text.endsWith('\n') ? res.text : `${res.text}\n`;
  fs.mkdirSync(info.folder, { recursive: true });
  fs.writeFileSync(path.join(info.folder, 'original.docx'), blob);
  const assets = Object.entries(res.media_base64 ?? {}).sort((a, b) => cmpStr(a[0], b[0])).map(([name, b64]) => {
    const data = Buffer.from(b64, 'base64'), mdir = path.join(info.folder, 'media');
    fs.mkdirSync(mdir, { recursive: true });
    fs.writeFileSync(path.join(mdir, name), data);
    return { path: `${folderRel}/media/${name}`, sha256: sha256Hex(data), role: 'image' };
  });
  const rawSha = sha256Hex(text);
  fs.writeFileSync(path.join(info.folder, 'raw.md'), text, 'utf-8');
  fs.writeFileSync(info.metaPath, `${JSON.stringify({ file: path.basename(srcPath), inbox_path: key, sha256: sha, text_sha256: rawSha, assets, acquired_at: nowIso() }, null, 2)}\n`, 'utf-8');
  return { folderRel, sha, rawRel: `${folderRel}/raw.md`, rawSha, origRel: `${folderRel}/original.docx`, assets, reused: false };
}

/** 合并阅读稿。有选用记录时只收用作工程依据的件、用选定的那一版，独立整理没有选用记录，收全部件。 */
function writeCombinedDrafts(featureDir, manifest) {
  const groups = new Map(), inbox = path.join(featureDir, 'inbox');
  const chosen = manifest.notes?.source_selection?.selected_items;
  const engineering = chosen && new Map(chosen.filter(s => s.usage === 'engineering').map(s => [entryKey(s), s]));
  // 按选用的那一版取，登记了新版本也不顶替；那一版找不到就不收，不拿别的版本凑
  const versionOf = (it, s) => [it, ...(it.history ?? []).toReversed()].find(v => v.source?.sha256 === s.original_sha256 && (v.reading?.sha256 ?? null) === (s.reading_sha256 ?? null));
  for (const now of manifest.items) {
    const pick = engineering?.get(itemKey(now)), it = engineering ? pick && versionOf(now, pick) : now;
    if (!it) continue;
    if (!['system', 'local'].includes(it.kind) || !it.reading?.path) continue;
    const tgt = it.class === 'AR' ? (it.kind === 'system' ? 'AR/design.md' : 'AR/story-src/upstream.md') : ({ RR: 'RR/prd.md', SR: 'SR/design.md', UX: 'assets/ux/README.md' }[it.class] ?? null);
    if (!tgt || (it.kind === 'local' && !fs.existsSync(path.join(inbox, ...(it.source?.inbox_path ?? '').split('/'))))) continue;
    const rFull = path.join(featureDir, ...it.reading.path.split('/'));
    if (!fs.existsSync(rFull)) continue;
    const o = it.source ?? {}, title = it.kind === 'system' ? [o.role, o.ticket, o.title].filter(Boolean).join(' ') : o.inbox_path;
    const body = reroot(fs.readFileSync(rFull, 'utf-8'), path.posix.dirname(it.reading.path), path.posix.dirname(tgt));
    if (!groups.has(tgt)) groups.set(tgt, []);
    groups.get(tgt).push({ sort: `${it.kind === 'system' ? 0 : 1}:${title}`, title, body, comp: `${it.id}@${it.version}` });
  }
  const written = [], held = [], heldDetails = [], removed = [];
  // 来源都不用了的合并稿一并撤掉，各版仍在 .backups。人改过的不动
  for (const [tgt, d] of Object.entries(manifest.drafts)) {
    const file = path.join(featureDir, ...tgt.split('/'));
    if (groups.has(tgt) || !d.versions?.length || fileDigest(file) !== d.versions.at(-1).current_sha256) continue;
    fs.rmSync(file);
    removed.push(tgt);
  }
  for (const [tgt, list] of [...groups.entries()].sort((a, b) => cmpStr(a[0], b[0]))) {
    list.sort((a, b) => cmpStr(a.sort, b.sort));
    const text = `${[GEN_MARK, '', ...list.flatMap(x => [`## ${x.title}`, '', demote(x.body.trim(), 2), ''])].join('\n').trimEnd()}\n`;
    const buf = Buffer.from(text, 'utf-8'), sha = sha256Hex(buf), comps = list.map(x => x.comp);
    const prevList = manifest.drafts[tgt]?.versions ?? [], last = prevList.at(-1) ?? null, tPath = path.join(featureDir, ...tgt.split('/')), have = fileDigest(tPath);
    if (have && have !== sha && have !== last?.current_sha256) {
      held.push(tgt);
      heldDetails.push({
        path: tgt,
        human_sha256: have,
        previous_generated_sha256: last?.current_sha256 ?? null,
        incoming_sha256: sha,
        incoming_components: comps,
      });
      continue;
    }
    if (have !== sha) { fs.mkdirSync(path.dirname(tPath), { recursive: true }); fs.writeFileSync(tPath, buf); written.push(tgt); }
    if (last && last.current_sha256 === sha && canonicalJson(last.components) === canonicalJson(comps)) {
      if (last.readable?.path && fileDigest(path.join(featureDir, ...last.readable.path.split('/'))) !== last.readable.sha256) {
        const proj = Buffer.from(reroot(text, path.posix.dirname(tgt), path.posix.dirname(last.readable.path)), 'utf-8');
        writeOnce(featureDir, last.readable.path, proj);
      }
      continue;
    }
    const ver = (last?.version ?? 0) + 1, stable = readPath(DRAFT_CLS[tgt], `${safeLabel(path.posix.basename(tgt, '.md'))}-聚合`, ver);
    const proj = Buffer.from(reroot(text, path.posix.dirname(tgt), path.posix.dirname(stable)), 'utf-8');
    writeOnce(featureDir, stable, proj);
    manifest.drafts[tgt] = { versions: [...prevList, { version: ver, current_sha256: sha, readable: { path: stable, sha256: sha256Hex(proj) }, components: comps, generated_at: nowIso() }] };
    for (const it of manifest.items) if (comps.includes(`${it.id}@${it.version}`)) it.adopted = { ...(it.adopted ?? {}), draft: tgt, stable_draft: stable, stable_sha256: sha256Hex(proj) };
  }
  return { written, held, heldDetails, removed };
}

const USAGES = new Set(['engineering', 'publication_only', 'images_only', 'excluded']);

/** 点名的后到件：`{ path, selected, quote }`。选用的必须带用户原话里的一段。返回来源键到取舍。 */
function arrivedItems(inv, rows, excerpt, problems) {
  const out = new Map();
  for (const row of rows ?? []) {
    const spec = posix(String(row?.path ?? '').trim()), hits = inv.items.filter(i => [i.key, i.path].includes(spec));
    if (hits.length !== 1) { problems.push(`--data.arrived「${spec}」${hits.length ? '对得上多件，请用盘点里的 key' : '不在本单盘点里'}`); continue; }
    if (row.selected && !row.quote) problems.push(`--data.arrived「${hits[0].key}」要选用，请在 quote 引用户原话里的一段`);
    else if (row.quote && excerpt !== null && !excerpt.includes(row.quote)) problems.push(`--data.arrived「${hits[0].key}」引的「${row.quote}」不在本次核到的原话里`);
    out.set(hits[0].key, { selected: row.selected === true, quote: row.quote ?? null });
  }
  return out;
}

/** 一种来源写法对得上盘点里的哪几件：来源键、相对路径、单号都认。 */
function itemsNamed(inv, raw) {
  const spec = posix(String(raw ?? '').trim()), exact = inv.items.filter(i => i.key === spec);
  if (exact.length) return exact;
  const [, scope, bare] = /^(?:(system|receipt|local|direct):)?(?:inbox\/)?(.*)$/.exec(spec);
  const origin = { system: 'system', receipt: 'system', local: 'inbox', direct: 'direct' }[scope];
  return inv.items.filter(i => (!origin || i.origin === origin)
    && (i.path === bare || (i.origin === 'system' && [i.ticket, `${i.class}:${i.ticket}`].includes(bare))));
}
/** 之前登记过、现在不在盘点里的件。 */
const goneNamed = (inv, raw) => inv.missing.find(m => m.key && [m.key, m.key.replace(/^\w+:/, '')].includes(posix(raw)));

/**
 * 能不能把核到的这句话写成选择。宿主只证明用户说过它，`confirm` 才是模型读过原话后认定范围已定。
 * 答复只管提问时那份盘点：去掉点名的后到件再比摘要，对不上就不写。那份盘点找不回时，只认原话点过名的件。
 * 件数只用来发现拿错，对得上也不证明是同一批。用户没被问就主动说的更正，也只改原话点到的件，本次委托里已选定的其余照旧。
 */
function judgeChoice(inv, choice, arrived, data, prior) {
  const { status, data: said, reason, issues } = choice;
  if (status !== 'ok') return { status, applied: false, reason, ...(issues ? { issues } : {}) };
  const rest = inv.items.filter(i => !arrived.has(i.key));
  const changed = choice.shown ? inventoryDigest(inv.feature, rest) !== choice.shown : null;
  const out = { status, applied: false, excerpt: said.excerpt ?? null, changed_since_question: changed };
  if (!choice.confirm) return { ...out, recovery: '范围尚未确定。请用一句新的问句等待用户的最终答复，按新问句核实并带 --confirm。' };
  const keep = Boolean(prior?.basis) && prior.origin_ref === said.origin_ref, amend = said.basis === 'statement' && keep;
  if (changed === null || amend) {
    const quoted = row => Boolean(row?.quote && said.excerpt?.includes(row.quote));
    const named = [...(data.arrived ?? []), ...(data.excluded ?? []), ...(data.items ?? data.overrides ?? [])], pictures = data.image_decisions ?? [];
    const only = new Set(named.filter(quoted).flatMap((row) => { const gone = goneNamed(inv, row.path), hits = itemsNamed(inv, row.path); return gone ? [gone.key] : hits.length === 1 ? [hits[0].key] : []; }));
    const images = pictures.filter(quoted), silent = [...named, ...pictures].filter(row => !quoted(row)).map(row => row?.path ?? row);
    const rest = { ...out, ...(silent.length ? { not_applied: silent } : {}) };
    if (only.size || images.length) return { ...rest, applied: true, only, images, keep, recovery: `${amend ? '' : '没有提问时的盘点摘要，'}只写入原话点过名的件，本次委托里已选定的照旧。其余见 unselected，只就它们问一句。` };
    return { ...rest, recovery: amend ? '主动更正只改原话点到的件。请在差异里逐件写明，每件用 quote 引他原话里的一段。'
      : choice.question ? '请从提问那次的回件取回 --shown-inventory 重跑，不重新提问。确实找不回时，在差异里逐件点名并用 quote 引用户原话。'
        : '请带上刚核对过的那份盘点的 --shown-inventory 重跑，不重新提问。' };
  }
  if (changed) return { ...out, recovery: '提问以后材料变了。后到的件在 arrived 里点名并写明用不用，原有的件换过或撤走时只就它问一句，其他件的答复继续有效。' };
  const told = /现有 (\d+) 份材料/.exec(said.question_excerpt ?? choice.question ?? '')?.[1];
  // 提问以后按答复排除或点用过的件，会让现在的件数与问句不同，两头之间都算同一次
  const counts = [rest, rest.map(i => ({ ...i, state: i.state === 'excluded' ? 'imported' : i.state, usage: null, previous_usage: null }))].map(items => describeInventory({ ...inv, items }).count);
  if (told && (told < Math.min(...counts) || told > Math.max(...counts))) return { ...out, recovery: '问句里的件数和这份盘点对不上，问句与摘要不是同一次的。请用提问那次回件里的参数重跑。' };
  return { ...out, applied: true };
}

/**
 * 把模型给的差异落到盘点的每一件上：用不用、给谁用、是什么。
 * 没提到的件沿用上次对同一字节的取舍，换过版的沿用上一版的用途，再按默认。`arrived` 是点名的后到件。
 * 给了 `only` 时别的件一律不动，不选也不排除：`kept` 是上次核过的选用记录，其中的取舍由 `selectionRecord` 原样留下。
 * 返回按来源键的 `chosen`、`excluded`、`classes` 和没选用的件。
 */
function decideSelection(inv, data, problems, arrived, only = null, kept = null) {
  const chosen = new Map(), excluded = new Map(), classes = new Map(), unselected = [];
  const find = (raw, wantSha, label) => {
    const spec = posix(String(raw ?? '').trim()), hits = itemsNamed(inv, raw);
    if (hits.length === 1 && wantSha && wantSha !== hits[0].sha256) {
      problems.push(`${label}「${spec}」摘要与当前原件不一致（原件已变更，请重新确认）`);
      return null;
    }
    if (hits.length === 1) return hits[0];
    problems.push(hits.length
      ? `${label}「${spec}」对得上多件，请使用明确来源键 ${hits.map(i => i.key).join(' 或 ')}`
      : `${label}「${spec}」不在本单盘点里，请按 status 返回的 key 指明`);
    return null;
  };
  const drop = (i, reason) => {
    chosen.delete(i.key);
    excluded.set(i.key, { key: i.key, sha256: i.sha256, reason: reason ?? '本轮明确排除', ...(i.assets ? { assets: i.assets } : {}) });
  };
  const apply = (entry, label) => {
    const row = typeof entry === 'string' ? { path: entry } : entry ?? {};
    const usages = [row.usages ?? row.usage ?? 'engineering'].flat().map(u => String(u ?? '').trim());
    const i = find(row.path, row.sha256, label);
    if (!i) return;
    if (!usages.length || usages.some(u => !USAGES.has(u))) { problems.push(`${label}「${i.key}」用途非法：${usages.join('、')}`); return; }
    if (row.class) {
      if (i.origin !== 'direct' || DIRECT[i.path]) problems.push(`${label}「${i.key}」的类别${i.origin === 'direct' ? '由所在位置决定' : i.origin === 'inbox' ? '写在 inbox/.classify.json' : '取自系统回执'}，不在这里改`);
      else if (!CLASSES.includes(row.class)) problems.push(`${label}「${i.key}」类别「${row.class}」非法（${CLASSES.join('/')}）`);
      else classes.set(i.key, row.class);
    }
    if (usages.includes('excluded')) { drop(i, row.reason); return; }
    if (i.state === 'unknown') { problems.push(`${label}「${i.key}」读不了（${i.reason}），不能选用`); return; }
    const outcast = (i.edited_from ?? []).filter(k => inv.items.some(o => o.key === k && (o.state === 'excluded' || excluded.has(k))));
    if (outcast.length && !row.reason) {
      problems.push(`${label}「${i.key}」由已排除的 ${outcast.join('、')} 合成，用户点名用这份改稿时请在 reason 写明原话`);
      return;
    }
    excluded.delete(i.key);
    chosen.set(i.key, { usages, reason: row.reason ?? null });
  };

  for (const ex of data.excluded ?? []) {
    const row = typeof ex === 'string' ? { path: ex } : ex ?? {};
    const gone = goneNamed(inv, row.path);
    if (gone) excluded.set(gone.key, { key: gone.key, sha256: gone.previous_sha256, reason: row.reason ?? '本轮明确排除' });
    else { const i = find(row.path, row.sha256, '排除项'); if (i) drop(i, row.reason); }
  }
  const whole = Array.isArray(data.items);
  const named = new Set(excluded.keys());
  const settled = new Set([...(kept?.selected_items ?? []), ...(kept?.excluded ?? [])].map(entryKey));
  for (const entry of whole ? data.items : data.overrides ?? []) {
    const before = chosen.size;
    apply(entry, whole ? '--data.items' : '--data.overrides');
    if (chosen.size > before) for (const k of chosen.keys()) named.add(k);
  }
  for (const [key, a] of arrived) if (a.selected && !chosen.has(key) && !excluded.has(key)) chosen.set(key, { usages: ['engineering'], reason: a.quote });
  if (only) for (const rows of [chosen, excluded]) for (const key of [...rows.keys()]) if (!only.has(key)) rows.delete(key);
  for (const i of inv.items) {
    if (only && !only.has(i.key)) {
      if (!settled.has(i.key) && i.state !== 'unknown') unselected.push({ key: i.key, reason: '这句原话没有点到它，用不用还没定' });
      continue;
    }
    if (named.has(i.key) || chosen.has(i.key) || excluded.has(i.key)) continue;
    if (arrived.has(i.key)) { unselected.push({ key: i.key, reason: '确认后新到，未选用' }); continue; }
    // 给了完整清单时只补系统件；一件都不选就是一件都不选
    const listedOnly = whole && !(i.origin === 'system' && data.items.length);
    if (i.state === 'excluded') drop(i, i.reason);
    else if (!listedOnly && usedByDefault(i)) chosen.set(i.key, { usages: i.usage ?? i.previous_usage ?? ['engineering'], reason: null });
    else if (i.state !== 'unknown') unselected.push({ key: i.key, reason: i.same_as ? `与 ${i.same_as} 相同` : i.edited_from ? '人改过的合并稿，点名才用' : '本轮没有点名' });
  }
  return { chosen, excluded, classes, unselected };
}

/** 收件箱里带系统回执的件：单号、角色、路径与字节都要对得上，对不上不能借手填分类绕过。 */
function receiptProblem(feature, rel, sha, r) {
  const ticket = ({ AR: feature, SR: r.parentNo, RR: r.rrNo })[r.role];
  if (r.reqNo !== feature) return `「${rel}」的系统回执归属单号（${r.reqNo ?? '缺失'}）与当前单号 ${feature} 不符，保留两版并由责任人核实来源，不得转手工分类绕过`;
  if (!SYS_ROLES.has(r.role) || !r.ticket || r.ticket !== ticket) return `「${rel}」的系统回执角色与关联单号不符（role=${r.role ?? '缺失'}，ticket=${r.ticket ?? '缺失'}，期望 ${ticket ?? '缺失'}），保留原件与差异`;
  if (![`inbox/${rel}`, rel].includes(posix(r.saved))) return `「${rel}」路径与系统回执记录（${r.saved ?? '缺失'}）不符，保留原件并核对来源回执`;
  if (r.sha256 !== sha) return `「${rel}」实际字节（${sha.slice(0, 12)}）与系统回执 .receipt.json（${String(r.sha256 ?? '缺失').slice(0, 12)}）不一致，保留两版并由责任人辨认，不按旧系统身份或手填分类直接采纳`;
  return null;
}

/** 把一份来源算成要写的文件：留存原件、阅读稿和图片。只在内存里算，同样的字节重跑得到同样的结果。 */
function renderSource(e, ver, conv, linkTo = null) {
  const { rel, blob, ext, cls, label, direct } = e;
  const out = { source: direct ? rel : keptPath(rel, blob), reading: null, assets: [], files: [] };
  const put = (p, buf) => { out.files.push([p, buf]); return { path: p, sha256: sha256Hex(buf) }; };
  const image = (p, buf) => { const a = { ...put(p, buf), role: 'image' }; if (!out.assets.some(x => x.path === a.path)) out.assets.push(a); return a.path; };
  if (IMG_EXTS.has(ext)) {
    const kept = image(`assets/ux/${storedName(path.posix.basename(rel), blob)}`, blob);
    return direct ? out : { ...out, source: kept };
  }
  if (!direct) out.files.push([out.source, blob]);
  const folder = `assets/${derivedName(direct ? `direct/${rel}` : e.r ? label : rel)}`;
  const readRel = readPath(cls, label, ver, ext === '.docx' ? '.md' : ext || '.md');
  const from = path.posix.dirname(readRel);
  const text = md => Buffer.from(md.endsWith('\n') ? md : `${md}\n`, 'utf-8');
  if (ext === '.docx') {
    const names = new Map(Object.entries(conv.media_base64 ?? {}).sort((a, b) => cmpStr(a[0], b[0])).map(([name, b64]) => {
      const buf = Buffer.from(b64, 'base64');
      return [`@media/${name}`, image(`${folder}/${storedName(name, buf)}`, buf)];
    }));
    if (cls === 'IMAGES') {
      if (!out.assets.length) throw new MaterialError('归为 IMAGES（只抽图）但文档内没有图片');
      return out;
    }
    out.reading = put(readRel, text(relinkMd(conv.text, p => (names.has(p) ? path.posix.relative(from, names.get(p)) : null))));
  } else if (!MD_EXTS.has(ext)) {
    out.reading = put(readRel, blob);
  } else if (direct) {
    const kept = new Map(e.images.map(([p, buf]) => [p, image(`${folder}/${storedName(path.posix.basename(p), buf)}`, buf)]));
    out.reading = put(readRel, Buffer.from(relinkMd(blob.toString('utf-8'), (p) => {
      const at = path.posix.normalize(path.posix.join(path.posix.dirname(rel), p));
      return path.posix.relative(from, kept.get(at) ?? at);
    }), 'utf-8'));
  } else {
    out.reading = put(readRel, text(relinkMd(blob.toString('utf-8'), (p) => {
      const to = linkTo(path.posix.normalize(path.posix.join(path.posix.dirname(rel), p)));
      return to ? path.posix.relative(from, to) : null;
    })));
  }
  return out;
}

/**
 * 登记收件箱与直放原稿。`choice` 是主会话向宿主核过的那句话，核得成、范围已定、盘点没变才写选用记录，否则只登记材料。
 * 转换和冲突检查都在写盘前做完，索引最后写；读不了或转不了的件写进 `unread`，不拖累别的件。
 */
export function importSources(projectRoot, feature, { featureDir: explicitDir = null, selectionData = null, receiptPath = null, choice = null } = {}) {
  const featureDir = explicitDir ? path.resolve(explicitDir) : resolveFeatureRoot(projectRoot, feature);
  const manifest = readMaterialManifest(featureDir) ?? { schema: 1, feature, digest: null, items: [], drafts: {}, notes: {} };
  const inbox = path.join(featureDir, 'inbox'), { sources, receipts, classify } = scanInbox(inbox);
  if (selectionData !== null && (typeof selectionData !== 'object' || Array.isArray(selectionData))) throw new MaterialError('--data 选择参数必须是 JSON 对象');
  const problems = [], unclassified = [];
  const data = selectionData ?? {};
  let receipt = null;
  if (receiptPath) {
    const checked = readVerifiedBatchReceipt(projectRoot, featureDir, feature, receiptPath);
    if (checked.ok) receipt = checked.receipt;
    else problems.push(checked.error);
  }
  const inv = buildInventory(projectRoot, { feature, featureRoot: featureDir, receipt });
  const arrived = arrivedItems(inv, data.arrived, choice?.status === 'ok' ? choice.data.excerpt ?? '' : null, problems);
  const { only = null, keep = false, images: pictures = data.image_decisions, ...confirmation } = choice ? judgeChoice(inv, choice, arrived, data, manifest.notes?.source_selection) : { applied: false };
  const kept = keep ? manifest.notes.source_selection : null;
  const { chosen, excluded, classes, unselected } = decideSelection(inv, data, problems, arrived, only, kept);
  const unread = new Map(inv.items.filter(i => i.state === 'unknown' && !excluded.has(i.key)).map(i => [i.key, { key: i.key, sha256: i.sha256, reason: i.reason }]));

  const onDisk = new Set(sources.map(full => posix(path.relative(inbox, full))));
  for (const k of Object.keys(classify)) if (!onDisk.has(k)) problems.push(`inbox/.classify.json 中的「${k}」不存在`);

  // 一、认身份和类别
  const entries = [];
  for (const item of inv.items) {
    if (item.origin === 'system' || item.state === 'unknown' || excluded.has(item.key)) continue;
    const direct = item.origin === 'direct', rel = item.path, r = direct ? null : receipts[rel] ?? null;
    const full = path.join(direct ? featureDir : inbox, ...rel.split('/')), ext = path.extname(rel).toLowerCase();
    const cls = r?.role ?? (direct ? DIRECT[rel] ?? classes.get(item.key) ?? item.class : classify[rel]) ?? null;
    if (r) {
      const wrong = receiptProblem(feature, rel, item.sha256, r);
      if (wrong) { problems.push(wrong); continue; }
    } else if (!cls) {
      // 不写选择时不要求给单目录里的散件归类，没登记的列在回件里
      if (direct && (!confirmation.applied || !chosen.has(item.key) && unselected.some(u => u.key === item.key && u.reason.startsWith('当时')))) continue;
      const fix = direct ? `在 --data 的 overrides 里写 {"path":"${item.key}","class":"${CLASSES.join(' | ')}"}，或写进 excluded` : `在 inbox/.classify.json 归类（${CLASSES.join('/')}）`;
      problems.push(`「${direct ? item.key : rel}」还没归类：${fix}`);
      unclassified.push({ key: direct ? item.key : rel, preview_path: relDisplay(projectRoot, full) });
      continue;
    } else if (!CLASSES.includes(cls)) { problems.push(`「${rel}」归类「${cls}」非法`); continue; }
    else if (cls === 'MEETING' && ext !== '.docx') { problems.push(`「${rel}」为 MEETING 但只收 .docx`); continue; }
    else if (IMG_EXTS.has(ext) && cls !== 'UX') { problems.push(`「${rel}」为图片，只能归 UX`); continue; }
    const id = r ? `system:${r.role}:${r.ticket}` : cls === 'MEETING' ? `meeting:${direct ? `direct/${rel}` : rel}` : item.key;
    const prev = manifest.items.find(it => (r ? it.id === id : itemKey(it) === item.key || it.id === item.key || it.id === `meeting:${rel}`));
    if (prev && prev.class !== cls) {
      const usage = prev.adopted?.draft ? `，关联草稿 ${prev.adopted.draft}` : '';
      problems.push(`「${rel}」已作为 ${prev.class} 导入（${prev.id}@v${prev.version}${usage}），不可借同键或 --retire 直接改归为 ${cls}；如需建立独立新来源请另存为新路径并按新采用决定办理`);
      continue;
    }
    const cur = manifest.items.find(it => it.id === id) ?? null;
    entries.push({
      item, rel, direct, r, full, ext, cls, id, cur, blob: fs.readFileSync(full), sha: item.sha256,
      images: (item.assets ?? []).filter(a => a.sha256).map(a => [a.path, fs.readFileSync(path.join(featureDir, ...a.path.split('/')))]),
    });
  }
  if (problems.length) {
    throw new MaterialError(problems.join('\n'), unclassified.length ? { rule: 'import_classification_required', unclassified } : null);
  }

  // 二、在内存里转换并算出全部要写的文件
  const names = new Map(), meetings = [], work = [];
  const convert = (e, ref) => {
    try { return runDocxSvg(['--convert', e.full, '--asset-ref', ref]); } catch (err) {
      unread.set(e.item.key, { key: e.item.key, sha256: e.sha, reason: `文档转换失败：${err.message}` });
      return null;
    }
  };
  const registeredAt = (rel, sha) => {
    const at = path.join(featureDir, ...rel.split('/'));
    return fileDigest(at) === sha;
  };
  const intact = (e) => {
    const { cur } = e;
    return (e.direct || registeredAt(cur.source.path, cur.source.sha256)) && (!cur.reading || registeredAt(cur.reading.path, cur.reading.sha256))
      && (cur.assets ?? []).every(a => registeredAt(a.path, a.sha256));
  };
  for (const e of entries) {
    const { cur, r, rel, ext, cls } = e;
    if (cls === 'MEETING') {
      const key = e.direct ? `direct/${rel}` : rel, folderRel = `AR/story-src/meetings/${derivedName(key)}/${e.sha.slice(0, 8)}`;
      try {
        const info = inspectMeetingDir(featureDir, folderRel, e.sha), conv = info.needConvert ? convert(e, 'media') : null;
        if (conv && info.exists) verifyMeetingRebuild(folderRel, info, conv);
        if (!info.needConvert || conv) meetings.push({ e, key, conv });
      } catch (err) { problems.push(err.message); }
      continue;
    }
    e.label = cur?.label ?? uniqueLabel(manifest.items, e.id, r ? `${r.role}-${r.ticket}` : `${path.posix.basename(rel, path.posix.extname(rel))}${e.direct ? '-直接' : ''}`, names);
    // 系统件的历史版本再次出现在同一路径时不算新版
    const same = e.direct ? cur?.source?.sha256 === e.sha && canonicalJson(cur.source.assets ?? []) === canonicalJson(e.item.assets ?? []) : cur && (cur.source?.sha256 === e.sha
      || (r && (cur.history ?? []).some(v => v.source?.inbox_path === rel && v.source?.sha256 === e.sha)));
    const wip = { e, ver: same ? cur.version : (cur?.version ?? 0) + 1, same: Boolean(same) };
    work.push(wip);
    if (MD_EXTS.has(ext) && !e.direct) continue;
    if (same && intact(e)) continue;
    const conv = ext === '.docx' ? convert(e, '@media') : null;
    if (ext === '.docx' && !conv) { work.pop(); continue; }
    const render = () => { wip.out = renderSource(e, wip.ver, conv); };
    try {
      render();
      if (same && (wip.out.reading?.sha256 ?? null) !== (cur.reading?.sha256 ?? null)) { Object.assign(wip, { same: false, ver: cur.version + 1 }); render(); }
    } catch (err) {
      work.pop();
      unread.set(e.item.key, { key: e.item.key, sha256: e.sha, reason: err.message });
    }
  }
  // 收件箱里的 Markdown 互相引用：被引用的件换了版本，引用它的阅读稿也要出新版
  const landing = new Map(manifest.items.filter(it => it.source?.inbox_path).map(it => [it.source.inbox_path, it.reading?.path ?? it.assets?.[0]?.path ?? it.source.path]));
  const mdWork = work.filter(w => !w.e.direct && MD_EXTS.has(w.e.ext));
  const landAt = (w) => { landing.set(w.e.rel, w.same && w.e.cur?.reading?.path ? w.e.cur.reading.path : readPath(w.e.cls, w.e.label, w.ver, w.e.ext)); };
  for (const w of work) if (w.out && !w.e.direct) landing.set(w.e.rel, w.out.reading?.path ?? w.out.assets[0]?.path ?? w.out.source);
  mdWork.forEach(landAt);
  for (let grew = true; grew;) {
    grew = false;
    for (const w of mdWork) {
      w.out = renderSource(w.e, w.ver, null, rel => landing.get(rel) ?? null);
      if (!w.same || w.out.reading.sha256 === w.e.cur.reading?.sha256) continue;
      Object.assign(w, { same: false, ver: w.e.cur.version + 1 });
      landAt(w);
      grew = true;
    }
  }
  for (const w of mdWork) if (w.same && intact(w.e)) w.out = null;
  const pending = new Map();
  for (const [rel, buf] of work.flatMap(w => w.out?.files ?? [])) {
    const full = path.join(featureDir, ...rel.split('/'));
    if (pending.has(rel) && !pending.get(rel).equals(buf)) problems.push(`${rel} 本批存在内容冲突，拒绝覆盖`);
    else if (fs.existsSync(full) && !fs.readFileSync(full).equals(buf)) problems.push(`${rel} 已存在且内容不同：留存文件不覆盖`);
    pending.set(rel, buf);
  }
  if (problems.length) throw new MaterialError(problems.join('\n'));

  // 三、写盘并登记，索引最后写
  const writtenPaths = [];
  try {
    for (const [rel, buf] of pending) if (writeOnce(featureDir, rel, buf)) writtenPaths.push(rel);
    const imported = [], reused = [], direct = [], meetingDirs = [];
    const register = (e, fields) => {
      const { cur, r, rel, sha } = e;
      const from = e.direct ? { direct_path: rel, ...(e.item.assets ? { assets: e.item.assets } : {}) } : { inbox_path: rel };
      manifest.items = [...manifest.items.filter(it => it.id !== e.id), {
        id: e.id, class: e.cls, version: (cur?.version ?? 0) + 1, acquired_at: nowIso(), ...fields,
        source: { path: fields.source, ...from, sha256: sha, ...(r ? { ticket: r.ticket, role: r.role, title: r.title, reqNo: r.reqNo, parentNo: r.parentNo, rrNo: r.rrNo, fetchedAt: r.fetchedAt, batch: r.batch } : {}) },
        history: cur ? [...(cur.history ?? []), { ...cur, history: undefined }] : [],
      }];
      (e.direct ? direct : imported).push(rel);
    };
    for (const { e, key, conv } of meetings) {
      const m = saveMeetingVersion(featureDir, e.full, key, { preConverted: conv });
      if (!m.reused) writtenPaths.push(m.origRel, m.rawRel, ...m.assets.map(a => a.path));
      if (e.cur?.source?.sha256 === m.sha) { reused.push({ file: e.rel, id: e.id, version: e.cur.version }); continue; }
      meetingDirs.push(m.folderRel);
      register(e, { kind: 'meeting', dir: m.folderRel, sha256: m.sha, source: m.origRel, reading: { path: m.rawRel, sha256: m.rawSha }, assets: m.assets });
    }
    for (const { e, ver, same, out } of work) {
      if (same) {
        const repaired = (out?.files ?? []).map(([rel]) => rel).filter(rel => writtenPaths.includes(rel));
        if (!e.direct) reused.push({ file: e.rel, id: e.id, version: ver, ...(repaired.length ? { repaired } : {}) });
        continue;
      }
      register(e, {
        kind: e.direct ? 'direct' : e.r ? 'system' : 'local', label: e.label, dir: `${e.label}-v${ver}`,
        sha256: out.reading?.sha256 ?? e.sha, source: out.source, reading: out.reading, assets: out.assets,
      });
    }
    manifest.notes = manifest.notes && typeof manifest.notes === 'object' ? manifest.notes : {};
    if (confirmation.applied) manifest.notes.source_selection = selectionRecord(projectRoot, featureDir, { feature, choice, receipt, inv, manifest, chosen, excluded, unread, images: pictures, only, kept });
    const { written: drafts, held, heldDetails, removed } = writeCombinedDrafts(featureDir, manifest);
    manifest.items.sort((a, b) => cmpStr(a.id, b.id));
    const digestRows = manifest.items.filter(it => it.kind !== 'answer').map(it => (it.kind === 'meeting' ? [it.id, it.source?.sha256] : [it.id, it.source?.sha256, it.reading?.sha256 ?? null, (it.assets ?? []).map(a => a.sha256).sort(cmpStr)])).sort((a, b) => cmpStr(String(a[0]), String(b[0])));
    manifest.digest = `sha256:${sha256Hex(canonicalJson(digestRows)).slice(0, 16)}`;
    atomicWriteJson(path.join(featureDir, 'AR', 'story-src', 'materials.json'), manifest);
    const dropped = droppedImages(data.image_decisions);
    const images = inv.gaps.filter(g => ['missing_image', 'outside_root'].includes(g.kind) && g.target && !dropped.has(g.image));
    return {
      ok: true, feature, digest: manifest.digest, material_basis: computeMaterialBasisFromDoc(manifest),
      inventory_path: `${relDisplay(projectRoot, featureDir)}/AR/story-src/materials.json`,
      imported: imported.sort(cmpStr), reused, meetings: meetingDirs, drafts, held, ...(heldDetails.length ? { held_details: heldDetails } : {}),
      ...(removed.length ? { drafts_removed: removed } : {}), direct,
      ...(unread.size ? { unread: [...unread.values()] } : {}), ...(images.length ? { missing_images: images } : {}),
      ...(unselected.length ? { unselected } : {}),
      ...(choice ? { confirmation } : {}),
      ...(manifest.notes.source_selection ? { source_selection: manifest.notes.source_selection } : {}),
    };
  } catch (err) {
    if (err instanceof MaterialError) {
      if (writtenPaths.length && !err.details?.written_paths) err.details = { ...(err.details ?? {}), written_paths: writtenPaths };
      throw err;
    }
    throw new MaterialError(`导入写盘中断：${err.message}`, writtenPaths.length ? { written_paths: writtenPaths } : null);
  }
}

/** 选用记录：凭哪句话（最初的委托、哪道题的哪句答复，或用户主动说的一句），选了哪些件、哪一版、给谁用，哪些明确不用，哪些到了但没读成。 */
function selectionRecord(projectRoot, featureDir, { feature, choice, receipt, inv, manifest, chosen, excluded, unread, images, only, kept }) {
  const items = new Map(inv.items.map(i => [i.key, i])), registered = new Map(manifest.items.map(it => [itemKey(it), it]));
  const shown = rel => relDisplay(projectRoot, path.join(featureDir, ...rel.split('/')));
  // 这句话没点到的件照原记录留下，换过版或已移走的仍是当时那一版
  const untouched = rows => (rows ?? []).filter(s => !only.has(entryKey(s)));
  const selectedItems = kept ? untouched(kept.selected_items) : [], left = kept ? untouched(kept.excluded) : [];
  for (const [key, { usages, reason }] of [...chosen].sort((a, b) => cmpStr(a[0], b[0]))) {
    if (unread.has(key)) continue;
    const item = items.get(key), sys = item.origin === 'system' ? receipt.items.find(r => r.origin === item.path) : null;
    const it = registered.get(key) ?? manifest.items.find(m => m.id === key);
    const fields = sys ? {
      kind: 'system', class: sys.role ?? null, version: sys.revision ?? `sha256:${sys.original_sha256.slice(0, 12)}`,
      role: sys.role ?? null, ticket: sys.ticket ?? null, title: sys.title ?? null, revision: sys.revision ?? null,
      authority: sys.authority ?? null, source_kind: sys.source_kind ?? sys.role ?? null,
      original_path: sys.original_path, original_sha256: sys.original_sha256,
      readable_path: sys.readable_path ?? null, readable_sha256: sys.readable_sha256 ?? null,
      ...(sys.assets?.length ? { assets: sys.assets } : {}),
    } : {
      kind: it.kind, class: it.class, version: it.version,
      original_path: shown(it.source.path), original_sha256: item.sha256,
      reading_path: it.reading ? shown(it.reading.path) : null, reading_sha256: it.reading?.sha256 ?? null,
      assets: (item.assets ?? it.assets ?? []).map(a => ({ path: shown(a.path), sha256: a.sha256 })),
    };
    for (const usage of usages) {
      selectedItems.push({ key, path: item.path, ...fields, usage: fields.class === 'IMAGES' && usage === 'engineering' ? 'images_only' : usage, ...(reason ? { reason } : {}) });
    }
  }
  // 依据照宿主返回的定位写，供之后重核和比对，不存用户原话
  const { basis, origin_ref, question_ref = null, reply_ref = null, message_ref = null } = choice.data;
  const decided = manifest.notes.source_selection?.image_decisions ?? [], redone = new Set((images ?? []).map(d => posix(d?.path)));
  return {
    locator: feature, basis, origin_ref, question_ref, question: basis === 'reply' ? choice.question : null, reply_ref, ...(message_ref ? { message_ref } : {}),
    ...(receipt ? { receipt } : {}),
    selected_items: selectedItems.sort((a, b) => cmpStr(entryKey(a), entryKey(b))), excluded: [...left, ...excluded.values()], unread: [...unread.values()],
    image_decisions: only ? [...decided.filter(d => !redone.has(posix(d?.path))), ...images] : Array.isArray(images) ? images : decided,
  };
}

export function previewSource(filePath) {
  const full = path.resolve(filePath);
  if (!fs.existsSync(full) || !fs.statSync(full).isFile()) throw new MaterialError(`「${filePath}」不存在`);
  const ext = path.extname(full).toLowerCase();
  if (ext === '.docx') return runDocxSvg(['--preview', full]);
  const buf = fs.readFileSync(full);
  if (IMG_EXTS.has(ext)) {
    return {
      ok: true, file: path.basename(full), path: full, kind: 'image',
      bytes: buf.length, sha256: sha256Hex(buf), images: [path.basename(full)],
    };
  }
  if (!isReadableUtf8Text(buf)) {
    throw new MaterialError(`「${filePath}」包含无效字节或非 UTF-8 文本，无法作为文本预览`);
  }
  return { ok: true, file: path.basename(full), kind: 'text', text: buf.toString('utf-8'), images: [] };
}

export function retireSource(projectRoot, feature, key, { featureDir: explicitDir = null } = {}) {
  const featureDir = explicitDir ? path.resolve(explicitDir) : resolveFeatureRoot(projectRoot, feature), inbox = path.join(featureDir, 'inbox');
  if (!key || key !== path.posix.normalize(key) || key.includes('\\') || key.startsWith('/') || key.startsWith('..')) throw new MaterialError(`--retire「${key}」请写相对 inbox 的 POSIX 路径`);
  const src = resolveAuthorizedPath(featureDir, [inbox], path.join(inbox, ...key.split('/')));
  const srcStat = fs.lstatSync(src, { throwIfNoEntry: false });
  if (!srcStat || srcStat.isSymbolicLink() || !srcStat.isFile()) throw new MaterialError(`--retire：inbox 中找不到普通文件「${key}」`);
  const cFile = path.join(inbox, '.classify.json');
  let classifyObj = null;
  if (fs.existsSync(cFile)) {
    let parsed;
    try { parsed = JSON.parse(fs.readFileSync(cFile, 'utf-8').replace(/^\uFEFF/, '')); } catch (err) { throw new MaterialError(`--retire：inbox/.classify.json 非法 JSON（${err.message}），原件保留未动`); }
    if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) throw new MaterialError('--retire：inbox/.classify.json 必须是 JSON 对象，原件保留未动');
    classifyObj = parsed;
  }
  const blob = fs.readFileSync(src), backupRel = keptPath(key, blob);
  const dest = resolveAuthorizedPath(featureDir, [featureDir], path.join(featureDir, ...backupRel.split('/')));
  const destExists = fs.existsSync(dest);
  if (destExists && !fs.readFileSync(dest).equals(blob)) {
    throw new MaterialError(`--retire：${backupRel} 已存在且内容不同，原件与分类均保留未动`);
  }
  if (destExists) {
    fs.unlinkSync(src);
  } else {
    fs.mkdirSync(path.dirname(dest), { recursive: true });
    fs.renameSync(src, dest);
  }
  let removed = false;
  if (classifyObj && Object.hasOwn(classifyObj, key)) {
    delete classifyObj[key];
    atomicWriteJson(cFile, classifyObj, { root: featureDir, allowedRoots: [inbox] });
    removed = true;
  }
  return { ok: true, retired: key, backup: backupRel, classify_key_removed: removed };
}

function validateMeetingCorrections(rawLines, rawCorr, label) {
  let entries;
  try { entries = JSON.parse(rawCorr.replace(/^\uFEFF/, '')); } catch (e) { return { problems: [`${label} 非法 JSON（${e.message}）`] }; }
  if (!Array.isArray(entries)) return { problems: [`${label} 必须是 JSON 数组`] };
  const problems = [], seen = new Set();
  entries.forEach((c, idx) => {
    const at = `${label}[${idx}]`;
    if (!c || typeof c !== 'object' || Array.isArray(c)) { problems.push(`${at} 必须是对象`); return; }
    const lineNo = c.line;
    if (!Number.isInteger(lineNo) || lineNo < 1 || lineNo > rawLines.length) {
      problems.push(`${at} 行号 ${lineNo} 越界（应在 1..${rawLines.length}）`);
    } else {
      if (seen.has(lineNo)) problems.push(`${at} 第 ${lineNo} 行重复纠偏`);
      seen.add(lineNo);
      if (typeof c.original !== 'string' || c.original !== rawLines[lineNo - 1]) {
        problems.push(`${at} 第 ${lineNo} 行 original 与 raw.md 原行不符`);
      } else if (typeof c.corrected !== 'string' || /[\r\n]/.test(c.corrected)) {
        problems.push(`${at} 第 ${lineNo} 行 corrected 必须为单行字符串（禁止换行）`);
      } else if (rawLines[lineNo - 1].trim() && !c.corrected.trim()) {
        problems.push(`${at} 第 ${lineNo} 行非空原行不得纠偏为空行`);
      }
    }
    if (!String(c.basis ?? '').trim()) problems.push(`${at} 缺少纠偏依据 basis`);
  });
  return { problems, entries };
}

export function applyMeetingCorrections(projectRoot, feature, { meeting = null, featureDir: explicitDir = null } = {}) {
  const featureDir = explicitDir ? path.resolve(explicitDir) : resolveFeatureRoot(projectRoot, feature);
  const manifest = readMaterialManifest(featureDir);
  if (!manifest || manifest.schema !== 1) throw new MaterialError('AR/story-src/materials.json 不存在或非 schema 1，请先导入材料');
  const meetings = (manifest.items ?? []).filter(it => it.kind === 'meeting');
  if (!meetings.length) throw new MaterialError('materials.json 中没有已导入的会议材料');
  const want = meeting ? String(meeting).trim().replace(/\\/g, '/').replace(/^\/+|\/+$/g, '') : null;
  let targets = meetings;
  if (want) {
    targets = meetings.filter(it => it.source?.inbox_path === want || it.dir === want || it.id === `meeting:${want}`
      || (it.source?.inbox_path && path.posix.basename(it.source.inbox_path) === want));
    if (!targets.length) throw new MaterialError(`materials.json 中找不到匹配会议「${meeting}」的已导入版本`);
    if (targets.length > 1) throw new MaterialError(`「${meeting}」匹配到多个同名会议，请传入完整相对路径（如 ${targets.map(t => t.source?.inbox_path || t.dir).join('、')}）`);
  }
  const problems = [], pendingWrites = [];
  for (const it of targets) {
    const folderRel = it.dir, folderAbs = path.join(featureDir, ...folderRel.split('/'));
    const rawRel = it.reading?.path || `${folderRel}/raw.md`, rawAbs = path.join(featureDir, ...rawRel.split('/'));
    const corrAbs = path.join(folderAbs, 'corrections.json');
    if (!fs.existsSync(corrAbs)) {
      if (want) problems.push(`${folderRel}/corrections.json 缺失（无须纠偏请写入 []）`);
      continue;
    }
    if (!fs.existsSync(rawAbs)) { problems.push(`${rawRel} 缺失`); continue; }
    const rawBytes = fs.readFileSync(rawAbs);
    if (fileDigest(path.join(featureDir, it.source.path)) !== it.source.sha256 || sha256Hex(rawBytes) !== it.reading.sha256) {
      problems.push(folderRel + ' 会议原件或原始可读稿已变，请先核对登记版本');
      continue;
    }
    const rawText = rawBytes.toString('utf-8').replace(/^\uFEFF/, '');
    const endsNl = rawText.endsWith('\n');
    const rawLines = rawText === '' ? [] : (endsNl ? rawText.slice(0, -1) : rawText).split(/\r?\n/);
    const corrBytes = fs.readFileSync(corrAbs);
    const { problems: pList, entries } = validateMeetingCorrections(rawLines, corrBytes.toString('utf-8'), `${folderRel}/corrections.json`);
    if (pList.length) { problems.push(...pList); continue; }
    const outLines = [...rawLines];
    for (const c of entries) outLines[c.line - 1] = c.corrected;
    const outText = outLines.length ? `${outLines.join('\n')}${endsNl ? '\n' : ''}` : '';
    const evRel = `${folderRel}/evidence.md`, evAbs = path.join(featureDir, ...evRel.split('/'));
    const adopted = entries.map(c => ({ line: c.line, basis: c.basis }));
    pendingWrites.push({ it, evRel, evAbs, outBuf: Buffer.from(outText, 'utf-8'), rawSha: sha256Hex(rawBytes), corrSha: sha256Hex(corrBytes), adopted, count: entries.length });
  }
  if (problems.length) throw new MaterialError(problems.join('\n'));
  const updated = [];
  for (const w of pendingWrites) {
    const tmp = path.join(path.dirname(w.evAbs), `.${path.basename(w.evAbs)}.${process.pid}.tmp`);
    fs.writeFileSync(tmp, w.outBuf);
    fs.renameSync(tmp, w.evAbs);
    const evSha = sha256Hex(w.outBuf);
    w.it.evidence = { path: w.evRel, sha256: evSha, raw_sha256: w.rawSha, corrections_sha256: w.corrSha, adopted_corrections: w.adopted };
    updated.push({ id: w.it.id, source: w.it.source?.inbox_path ?? null, dir: w.it.dir, evidence: w.evRel, sha256: evSha, corrections_count: w.count, adopted_corrections: w.adopted });
  }
  if (updated.length) atomicWriteJson(path.join(featureDir, 'AR', 'story-src', 'materials.json'), manifest);
  return { ok: true, feature, updated };
}

function registeredLookup(manifest) {
  if (!manifest || manifest.schema !== 1 || !Array.isArray(manifest.items)) {
    throw new MaterialError(`AR/story-src/materials.json schema=${manifest?.schema ?? '缺失'}，本版仅支持 schema 1`);
  }
  const byPath = new Map(), acquired = new Map();
  for (const it of manifest.items) {
    const add = (p, role, sha, kind, origin, ver, ref) => p && byPath.set(p, { path: p, role, sha256: sha, source_id: it.id, kind, dir: it.dir, version: ver, origin, acquired_at: it.acquired_at, ...(ref ? { reference: ref } : {}) });
    for (const h of [...(it.history ?? []), it]) {
      const ver = h.version ?? it.version;
      acquired.set(`${it.id}@${ver}`, h.acquired_at ?? it.acquired_at ?? '');
      if (h.evidence?.path) add(h.evidence.path, 'text', h.evidence.sha256, h.kind, h.source, ver);
      if (h.reading?.path) add(h.reading.path, h.kind === 'answer' ? 'answer' : h.kind === 'meeting' ? 'raw' : 'text', h.reading.sha256, h.kind, h.source, ver);
      if (h.source?.path) add(h.source.path, h.kind === 'answer' ? 'answer_record' : (h.reading?.path ? 'original' : 'image'), h.source.sha256, h.kind, h.source, ver);
      for (const a of h.assets ?? []) add(a.path, a.role ?? 'image', a.sha256, h.kind, h.source, ver);
      if (h.source?.inbox_path) { const st = h.reading ?? h.source; add(`inbox/${h.source.inbox_path}`, 'alias', h.source.sha256, h.kind, h.source, ver, { path: st.path, sha256: st.sha256 }); }
    }
  }
  for (const [dp, d] of Object.entries(manifest.drafts ?? {})) {
    for (const v of d.versions ?? []) if (v.readable?.path) byPath.set(v.readable.path, { path: v.readable.path, role: 'text', sha256: v.readable.sha256, source_id: `draft:${dp}`, kind: 'draft', version: v.version, components: v.components ?? [], acquired_at: v.generated_at ?? '' });
    const last = d.versions?.at(-1);
    if (last?.readable?.path) byPath.set(dp, { path: dp, role: 'text', sha256: last.current_sha256, source_id: `draft:${dp}`, kind: 'draft', version: last.version, components: last.components ?? [], acquired_at: last.generated_at ?? '', reference: { path: last.readable.path, sha256: last.readable.sha256 } });
  }
  return { byPath, acquired };
}

function fillScopeItems(featureDir, projectRoot, wanted) {
  const manifest = readMaterialManifest(featureDir);
  if (!manifest) throw new MaterialError('AR/story-src/materials.json 不存在，先导入材料');
  const { byPath, acquired } = registeredLookup(manifest), featRel = posix(path.relative(path.resolve(projectRoot), path.resolve(featureDir)));
  return (wanted ?? []).map((item) => {
    if (!item?.item_id || !['requirement', 'goal', 'invariant', 'high_risk'].includes(item?.kind) || !item?.source || !String(item?.authority?.owner ?? '').trim() || !['formal_requirement', 'non_formal_maintenance', 'unspecified'].includes(item?.authority?.formality)) {
      throw new MaterialError(`需求条目字段不齐或非法：${JSON.stringify(item)}`);
    }
    const [head, ...frag] = String(item.source).replace(/\\/g, '/').trim().split('#');
    const rel = head.startsWith(`${featRel}/`) ? head.slice(featRel.length + 1) : head;
    let rec = byPath.get(rel);
    if (!rec) throw new MaterialError(`「${item.source}」不是材料索引登记的文件`);
    const diskSha = fileDigest(path.join(featureDir, ...rec.path.split('/')));
    if (!diskSha || diskSha !== rec.sha256) throw new MaterialError(`登记文件 ${rec.path} 摘要对不上或不存在`);
    if (rec.reference?.path) rec = byPath.get(rec.reference.path) ?? rec;
    const sourceRef = `${featRel}/${rec.path}${frag.length ? `#${frag.join('#')}` : ''}`;
    const sourceKind = rec.kind === 'answer' ? 'human_statement' : rec.kind === 'meeting' ? 'meeting_record' : rec.role === 'image' ? 'requirement_image' : (rec.kind === 'draft' || rec.role === 'text') ? 'requirement_reading' : 'requirement_material';
    const entry = {
      item_id: item.item_id, kind: item.kind, source_ref: sourceRef, source_sha256: `sha256:${rec.sha256}`,
      ...(item.pinned_version === true ? { pinned_version: true } : {}),
      provenance: { source_kind: sourceKind, source_ref: sourceRef, ...(rec.source_id && rec.version ? { source_revision: `${rec.source_id}@v${rec.version}` } : {}), observed_at: String(acquired.get(`${rec.source_id}@${rec.version}`) || rec.acquired_at || nowIso()), evidence_strength: 'observed', extraction_method: rec.kind === 'answer' ? 'recorded_user_reply' : 'imported_file_observation' },
      authority: { owner: String(item.authority.owner).trim(), formality: item.authority.formality },
    };
    return { entry, row: rec };
  });
}

function runPublicMaterializationCheck(projectRoot, blueprintId, candidateAbs) {
  const root = path.resolve(projectRoot);
  const harnessDir = path.join(root, 'framework', 'harness');
  if (!fs.existsSync(path.join(harnessDir, 'package.json'))) {
    throw new MaterialError('缺少 framework/harness/package.json，无法执行公开来源物化校验');
  }
  const npmArgs = [
    'run', '--silent', 'check:component-blueprint', '--',
    '--project-root', root,
    '--blueprint', String(blueprintId),
    '--materialization', candidateAbs,
    '--json',
  ];
  const nodeDir = path.dirname(process.execPath);
  const npmCliCandidates = [
    path.join(nodeDir, 'node_modules', 'npm', 'bin', 'npm-cli.js'),
    path.resolve(nodeDir, '..', 'lib', 'node_modules', 'npm', 'bin', 'npm-cli.js'),
  ];
  const npmCli = npmCliCandidates.find(p => fs.existsSync(p)) ?? null;
  const proc = npmCli
    ? spawnSync(process.execPath, [npmCli, ...npmArgs], { cwd: harnessDir, encoding: 'utf8', maxBuffer: 16 * 1024 * 1024, timeout: 120_000 })
    : spawnSync('npm', npmArgs, { cwd: harnessDir, encoding: 'utf8', maxBuffer: 16 * 1024 * 1024, timeout: 120_000 });
  if (proc.error) {
    throw new MaterialError(`公开来源检查进程启动失败：${proc.error.message}`);
  }
  let parsed;
  try {
    parsed = JSON.parse(String(proc.stdout ?? '').trim());
  } catch {
    throw new MaterialError(`公开来源检查未返回可解析 JSON（退出码 ${proc.status}）：${String(proc.stderr || proc.stdout || '').trim().slice(0, 240)}`);
  }
  const modes = Array.isArray(parsed?.host_seam_modes) ? parsed.host_seam_modes : [];
  if (parsed?.blueprint_id !== String(blueprintId) || !modes.includes('requirement-source-materialization') || !Array.isArray(parsed?.issues)) {
    throw new MaterialError('公开来源检查回件主体或模式不匹配，保留原件未覆盖');
  }
  const blockers = parsed.issues.filter(i => i?.severity === 'BLOCKER');
  if (proc.status !== 0 || parsed.status !== 'PASS' || blockers.length) {
    const detail = blockers.length
      ? blockers.map(b => `${b.id}(${b.path}): ${b.message}`).join('；')
      : `status=${parsed.status}，退出码=${proc.status}`;
    throw new MaterialError(`原生来源检查未通过：${detail}`);
  }
  return parsed.issues;
}

export function materializeScope(projectRoot, feature, wanted, { blueprintId = feature, componentId = null, featureDir: explicitDir = null } = {}) {
  const featureDir = explicitDir ? path.resolve(explicitDir) : resolveFeatureRoot(projectRoot, feature);
  const manifest = readMaterialManifest(featureDir);
  if (!manifest) throw new MaterialError('AR/story-src/materials.json 不存在，先导入材料');
  const filled = fillScopeItems(featureDir, projectRoot, wanted), items = filled.map(f => f.entry);
  const hasSystem = filled.some(({ row }) => row.kind === 'system' || (row.components ?? []).some(c => String(c).startsWith('system:')));
  if (!hasSystem && !componentId) return { ok: true, current_scope_items: items };
  const bpDir = path.join(featureDir, 'blueprint');
  const bpFile = path.join(bpDir, 'component-blueprint.yaml');
  const owner = fs.existsSync(bpFile) ? (/^component_id:\s*["']?([^"'\s#]+)/m.exec(fs.readFileSync(bpFile, 'utf-8'))?.[1] ?? null) : null;
  if (owner && componentId && owner !== componentId) throw new MaterialError(`蓝图 ${blueprintId} 归属组件 ${owner}，不是 --component 给的 ${componentId}`);
  const finalComp = owner || componentId;
  if (!finalComp) throw new MaterialError('条目来自需求系统，蓝图尚未建立时需传入 --component <组件标识>');
  const envelope = { artifact: 'requirement-source-materialization@1', blueprint_id: blueprintId, component_id: finalComp, producer: { provider_id: 'story-cli', materialized_at: nowIso() }, items };

  // 先在授权 blueprint 目录写临时候选文件，经公开单模式 check:component-blueprint 校验通过后才原子替换；失败保留原件并清临时件
  const dest = resolveAuthorizedPath(projectRoot, [featureDir], path.join(bpDir, 'requirement-source-materialization.json'));
  const prev = readJsonOrNull(dest);
  const core = d => d && canonicalJson({ artifact: d.artifact, blueprint_id: d.blueprint_id, component_id: d.component_id, items: d.items });
  const candidateAbs = resolveAuthorizedPath(
    projectRoot,
    [featureDir],
    path.join(bpDir, `.requirement-source-materialization.${process.pid}.${Date.now()}.candidate.json`),
  );
  let issues = [];
  try {
    atomicWriteJson(candidateAbs, envelope, { root: projectRoot, allowedRoots: [featureDir] });
    issues = runPublicMaterializationCheck(projectRoot, blueprintId, candidateAbs);
    if (core(prev) !== core(envelope)) {
      fs.renameSync(candidateAbs, dest);
    }
  } finally {
    try { if (fs.existsSync(candidateAbs)) fs.unlinkSync(candidateAbs); } catch {}
  }
  return { ok: true, materialization: posix(path.relative(projectRoot, dest)), current_scope_items: items, issues };
}
