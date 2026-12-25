#!/usr/bin/env node
/**
 * 外部取材动作（binding: `blueprint-fetch-source`, at: `component-design.before_source_binding@1`）。
 *
 * - 输入载荷：`{ project_root, plugin_id, locator, request_ref, blueprint_id, component_id, material_dir, origin, interaction, selection_sha256 }`；
 * - 用户的选择由主会话核实并登记，宿主复核后把结果放在 `interaction` 里交来。本动作只比对，不查交互，也不凭委托消息相同放行；
 *   `selection_sha256` 是续办时带来的选用摘要，要与现在的选用记录是同一份，没带时按记录和磁盘实物核；
 * - 所有写入严格限定在宿主传入的 `material_dir` 内（经 `resolveAuthorizedPath` 强制约束）；
 * - 普通目录（`local:`）按目录读取；单目录和它的收件箱按那张单办。选择缺失、身份不符或全部排除时绝不退回整目录扫描；
 * - 系统件、直放原稿与收件箱走同一按件身份、版本与用途分派（工程正文 → `materialization`，辅助图 → `material_sources`，出版查阅 → `publication_sources`）；
 * - 任一承载本单决定的可读非图片单件 > 262144 字节（256 KiB）或转换/读取失败时返回合法 `waiting`，不截断、不伪报 `success`。
 */
import * as fs from 'node:fs';
import * as path from 'node:path';
import { fileURLToPath } from 'node:url';
import {
  atomicWriteJson, CU_PREFIX, enterpriseUnavailable, isValidFeatureId, LEFTOVER_ENTERPRISE, plainFeatureRoot,
  relDisplay, resolveAuthorizedPath, sha256Hex, sameTicket, sourceOf, ticketOfDir,
} from '../shared/paths.mjs';
import { acquire, readBatch } from '../../skills/story/scripts/core/material-batch.mjs';
import { batchPieces, buildInventory, droppedImages, entryKey, fileDigest, hasLocalMaterial, runDocxSvg, selectionScope, systemItemId } from '../../skills/story/scripts/core/material-inventory.mjs';

const MAX_READABLE_BYTES = 262144; // 256 KiB 单件可读正文上限
const REASON_RE = /^[a-z][a-z0-9_-]{0,63}$/;
const STABLE_ID_RE = /^[A-Za-z0-9][A-Za-z0-9._:-]*$/;
const cmpStr = (a, b) => (a < b ? -1 : a > b ? 1 : 0);
const posix = p => String(p ?? '').split(path.sep).join('/');

function sanitizeUnlockCondition(text) {
  const cleaned = String(text ?? '')
    .replace(/[\x00-\x1f\x7f]+/g, ' ')
    .replace(/\s+/g, ' ')
    .trim();
  const base = cleaned || '请补全或修正本单来源材料后继续原请求。';
  return base.length <= 500 ? base : `${base.slice(0, 497)}...`;
}

function makeWaiting(reason, unlockCondition, extra = null) {
  const safeReason = REASON_RE.test(String(reason ?? '')) ? String(reason) : 'source_unavailable';
  const out = {
    status: 'waiting',
    reason: safeReason,
    unlock_condition: sanitizeUnlockCondition(unlockCondition),
  };
  if (safeReason === 'version_conflict' && extra?.remote_version) {
    out.remote_version = extra.remote_version;
  }
  return out;
}

function makeStableItemId(item, index, used) {
  let raw = (item.kind === 'system' && systemItemId(item.role, item.ticket))
    || `src-${index + 1}-${String(item.readable_sha256 || '').slice(0, 8) || 'item'}`;
  raw = raw.replace(/[^A-Za-z0-9._:-]+/g, '-').replace(/^[^A-Za-z0-9]+/, '');
  if (!STABLE_ID_RE.test(raw)) raw = `item-${index + 1}`;
  let id = raw;
  let n = 2;
  while (used.has(id)) {
    id = `${raw}-${n}`;
    n += 1;
  }
  used.add(id);
  return id;
}

/** 认来源：普通目录直接读，单号、单目录和收件箱都按单办。明示本地时不联网，也不接受 CU 编码冒充外部定位符。 */
function resolveAcquireSource(ctx, projectRoot) {
  const locator = String(ctx?.locator ?? '').trim();
  const blueprintId = String(ctx?.blueprint_id ?? '').trim();
  if (!locator) {
    return { error: makeWaiting('missing_locator', '原请求缺少外部来源定位符 locator，请明确单号或本地来源路径后继续。') };
  }
  const ticket = (feature, kind, allowNetwork) => ({
    source: { projectRoot, feature, locator: feature, kind, featureRoot: plainFeatureRoot(projectRoot, feature), allowNetwork },
  });
  if (locator.startsWith('local:')) {
    const abs = resolveAuthorizedPath(projectRoot, [projectRoot], locator.slice('local:'.length).trim());
    const id = ticketOfDir(projectRoot, abs);
    if (id) return ticket(id, sourceOf(projectRoot, id).kind === 'system' ? 'system' : 'local', false);
    return { source: { projectRoot, feature: blueprintId || path.basename(abs), locator, kind: 'local', sourceDir: abs, allowNetwork: false } };
  }
  if (locator.startsWith(CU_PREFIX)) {
    return { error: makeWaiting('invalid_locator', `取材动作不接受施工单位编码（${locator}）冒充外部来源定位符，请传真实单号或本地来源。`) };
  }
  const origin = sourceOf(projectRoot, locator);
  if (origin.kind === 'unknown') return { error: makeWaiting('enterprise_unavailable', enterpriseUnavailable(origin.reason)) };
  if (origin.kind === 'system') return ticket(origin.ticket, 'system', true);
  if (isValidFeatureId(locator) && hasLocalMaterial(plainFeatureRoot(projectRoot, locator))) return ticket(locator, 'local', false);
  return { error: makeWaiting('invalid_locator', `请指明外部单号或已存在的本地单号，本地原件由原请求直接读取。${origin.leftover ? LEFTOVER_ENTERPRISE : ''}`) };
}

function copyBatchFile(projectRoot, materialDirAbs, relInsideBatch, srcAbs, expectedSha = null) {
  const bytes = fs.readFileSync(srcAbs);
  const actualSha = sha256Hex(bytes);
  if (expectedSha && actualSha !== expectedSha) return null;
  const targetAbs = resolveAuthorizedPath(projectRoot, [materialDirAbs], path.join(materialDirAbs, ...relInsideBatch.split('/')));
  if (fs.existsSync(targetAbs)) {
    if (!fs.readFileSync(targetAbs).equals(bytes)) return null;
  } else {
    fs.mkdirSync(path.dirname(targetAbs), { recursive: true });
    fs.writeFileSync(targetAbs, bytes, { flag: 'wx' });
  }
  return { path: relDisplay(projectRoot, targetAbs), sha256: actualSha, bytes: bytes.length, rawBytes: bytes };
}

function writeBatchBytes(projectRoot, materialDirAbs, relInsideBatch, bytes) {
  const targetAbs = resolveAuthorizedPath(projectRoot, [materialDirAbs], path.join(materialDirAbs, ...relInsideBatch.split('/')));
  if (fs.existsSync(targetAbs)) {
    if (!fs.readFileSync(targetAbs).equals(bytes)) return null;
  } else {
    fs.mkdirSync(path.dirname(targetAbs), { recursive: true });
    fs.writeFileSync(targetAbs, bytes, { flag: 'wx' });
  }
  return { path: relDisplay(projectRoot, targetAbs), sha256: sha256Hex(bytes), bytes: bytes.length };
}

/** 还没有选用记录时该运行的唯一一条命令：外部单先取件，其余直接盘点。 */
function selectionCommand(projectRoot, source, requestRef) {
  const batches = path.join(source.featureRoot, 'materials');
  const fetched = fs.existsSync(batches) ? fs.readdirSync(batches).map(d => path.join(batches, d, '.batch-receipt.json')).filter(f => fs.existsSync(f)) : [];
  const verb = source.kind === 'system' && source.allowNetwork && !fetched.length ? `init ${source.feature}`
    : `status --feature ${source.feature}${fetched.length === 1 ? ` --receipt ${relDisplay(projectRoot, fetched[0])}` : ''}`;
  return `story-cli ${verb} --request-file ${requestRef || '<本请求>'} --json`;
}

/** 选中的一件现在在哪、还是不是那一版。返回原件和随附图的位置，变化写进 `changed`。 */
function locateSelected(projectRoot, source, { ent, key, assets, images }, changed) {
  const within = p => resolveAuthorizedPath(projectRoot, [source.featureRoot], p);
  const rel = key.slice(key.indexOf(':') + 1);
  let abs = null;
  try {
    const inboxAbs = key.startsWith('local:') ? path.join(source.featureRoot, 'inbox', ...rel.split('/')) : null;
    // 收件箱原件被移走时用登记时留存的副本；直放件和系统件只认原位置
    abs = inboxAbs && fs.existsSync(inboxAbs) ? within(inboxAbs) : ent.original_path ? within(ent.original_path) : null;
  } catch { changed.push(`${key} 路径越界`); return null; }
  const sha = abs && fileDigest(abs);
  if (!sha) { changed.push(`${key} 原件已缺失`); return null; }
  if (sha !== ent.original_sha256) { changed.push(`${key} 内容已变化`); return null; }
  for (const a of assets) {
    let at = null;
    try { at = within(a.path); } catch { /* 引到单目录以外的图从来没有选入 */ }
    const now = at && fileDigest(at);
    if ((now ?? null) !== (a.sha256 ?? null)) changed.push(`${key} 的随附图 ${a.path} ${!now ? '已缺失' : a.sha256 ? '已更换' : '补上了'}`);
  }
  return { abs, images: images.map(i => ({ ...i, abs: path.resolve(projectRoot, i.path) })) };
}

/**
 * 宿主交来的已核事实与选用记录是不是同一组定位。起点相同还不够：用户可能已在问答里改选。
 * 返回停等说明，相符时返回 null。
 */
function choiceMismatch(source, sel, fact, requestRef, digest) {
  const again = `带上 source_interaction 续办本请求 ${requestRef || ''}`.trim();
  if (sel.locator !== source.feature || (fact?.status === 'ok' && !sameTicket(source.projectRoot, fact.data?.subject_ref, source.feature))) {
    return makeWaiting('confirmation_invalid', `核实结果或选用记录说的不是 ${source.feature}。请主会话按本单最新答复重跑 story-cli import。`);
  }
  if (!sel.basis) return makeWaiting('confirmation_unverified', `${source.feature} 的选用记录没有核实依据，其中的件只作候选。请主会话用原问题重跑 story-cli import 补核，不让用户重答。`);
  if (fact?.status !== 'ok') {
    const why = fact?.status === 'stale' ? '用户后来更正过，请主会话先按更正的原话重跑 story-cli import' : '宿主没有交来核实结果，记录和材料都保留，不让用户重答';
    return makeWaiting('confirmation_unverified', `${why}，再${again}。`);
  }
  if (fact.data.basis === 'origin' && sel.basis !== 'origin') return makeWaiting('confirmation_unverified', `用户后来又定过范围，宿主这次只核了最初的委托。请主会话${again}。`);
  const same = ['basis', 'origin_ref', 'question_ref', 'reply_ref', 'message_ref'].every(k => (fact.data[k] ?? null) === (sel[k] ?? null));
  if (!same) return makeWaiting('confirmation_invalid', '用户已经改选，选用记录还没跟上。请主会话按最新的话重跑 story-cli import，不重新提问。');
  return !digest || digest === selectionScope(sel).sha256 ? null : makeWaiting('confirmation_invalid', `续办带来的选用摘要与现在的选用记录不是同一份。请主会话重跑 status 取最新的 source_interaction，再${again}。`);
}

/**
 * 解析按单同轮材料确认集合（唯一分派入口）：
 * - 普通目录与只取件的请求直达；
 * - 未完成本轮确认时统一返回 waiting(source_selection_required)，外部请求次数为零；
 * - 已确认的件先逐件核原件和随附图，收齐全部变化一次返回，再按用途分派。
 */
function resolveSameTurnSelection(projectRoot, materialDirAbs, source, ctx) {
  const requestRef = ctx.request_ref;
  if (!source.featureRoot || ctx.origin?.source_only === true) return { mode: 'direct_acquire' };

  const matPath = path.join(source.featureRoot, 'AR', 'story-src', 'materials.json');
  let manifest = null;
  if (fs.existsSync(matPath)) {
    try {
      manifest = JSON.parse(fs.readFileSync(matPath, 'utf8'));
    } catch (err) {
      return { error: makeWaiting('source_selection_unreadable', `材料索引不可读（${err.message}），未回退扫描整目录，请修复后继续。`) };
    }
  }
  const sel = manifest?.notes?.source_selection;
  if (!sel || typeof sel !== 'object') {
    return {
      error: makeWaiting('source_selection_required',
        `${source.feature} 还没有确认本轮材料。请主会话运行 ${selectionCommand(projectRoot, source, requestRef)}，展示其中的问题，按答复导入后续办本请求。`),
    };
  }

  const mismatch = choiceMismatch(source, sel, ctx.interaction, requestRef, ctx.selection_sha256);
  if (mismatch) return { error: mismatch };
  if (sel.receipt && sel.receipt.reqNo !== source.feature) {
    return { error: makeWaiting('source_changed_after_confirmation', '本轮登记的系统回执单号与当前请求不符，请回原请求重新核对来源。') };
  }

  const inv = buildInventory(projectRoot, { feature: source.feature, featureRoot: source.featureRoot, receipt: sel.receipt ?? null });
  const excluded = new Set((sel.excluded ?? []).map(entryKey));
  const known = new Set([...(sel.selected_items ?? []), ...(sel.unread ?? []), ...(sel.excluded ?? [])].map(entryKey));
  const missing = [
    ...(sel.unread ?? []).map(u => ({ kind: entryKey(u), reason: u.reason })),
    ...inv.items.filter(i => (!known.has(i.key) || (i.state === 'pending' && !i.previous_usage)) && !i.edited_from && !i.same_as && i.state !== 'unknown')
      .map(i => ({ kind: i.key, reason: known.has(i.key) ? '确认后换过，未选用' : i.state === 'imported' ? '已登记，本轮未选用' : '确认后新到，未选用' })),
  ];
  const batchMeta = {
    mode: source.kind,
    feature: source.feature,
    resumable_feature: source.feature,
    locator: source.locator,
    acquired_at: new Date().toISOString().replace(/\.\d{3}Z$/, 'Z'),
    destination: relDisplay(projectRoot, materialDirAbs),
    items: [], images: [], originals: [], reviews: [], missing, remote_baseline: null,
  };

  const changed = [], rows = [];
  for (const piece of batchPieces(sel, relDisplay(projectRoot, source.featureRoot))) {
    if (excluded.has(piece.key) || piece.usage === 'excluded') continue;
    const at = locateSelected(projectRoot, source, piece, changed);
    if (at) rows.push({ ...piece, ...at });
  }
  if (changed.length) {
    return { error: makeWaiting('source_changed_after_confirmation', `以下材料在确认后有变化，请回原请求只重核这些件，其余保留：${[...new Set(changed)].join('；')}`) };
  }

  const files = [], pubOnlyPaths = [], extraImages = [];
  const supplied = new Set();
  const supply = (file) => { if (!supplied.has(file.origin)) { supplied.add(file.origin); files.push(file); } };
  const conflict = rel => ({ error: makeWaiting('source_acquisition_error', `材料落盘冲突：${rel}，请由宿主重新签发空目录`) });
  for (const { ent, key, kind, usage, picture, name, side, place, abs, sha256, images } of rows) {
    if (usage === 'publication_only') {
      for (const want of [{ place, abs, sha256 }, ...images]) {
        const copied = copyBatchFile(projectRoot, materialDirAbs, want.place, want.abs, want.sha256);
        if (!copied) return conflict(want.place);
        pubOnlyPaths.push(copied.path);
      }
      continue;
    }
    if (usage === 'images_only') {
      const addImage = (origin, saved) => extraImages.push({ origin, path: saved.path, sha256: saved.sha256, bytes: saved.bytes, kind: kind === 'system' ? kind : 'local' });
      if (picture || images.length) {
        for (const want of picture ? [{ place, abs, sha256 }] : images) {
          const copied = copyBatchFile(projectRoot, materialDirAbs, want.place, want.abs, want.sha256);
          if (!copied) return conflict(want.place);
          addImage(picture ? side : `${side}#${path.posix.basename(want.rel)}`, copied);
        }
      } else if (path.extname(abs).toLowerCase() === '.docx') {
        let converted;
        try {
          converted = runDocxSvg(['--convert', abs, '--asset-ref', '@media']);
        } catch (err) {
          return { error: makeWaiting('source_unreadable', `仅取图文档转换失败（${key}）：${err.message}`) };
        }
        const media = Object.entries(converted.media_base64 ?? {}).sort((a, b) => cmpStr(a[0], b[0]));
        if (!media.length) missing.push({ kind: side, reason: '仅取图文档内未包含可提取图片，已跳过正文' });
        for (const [name, b64] of media) {
          const saved = writeBatchBytes(projectRoot, materialDirAbs, `${place}/${path.posix.basename(name)}`, Buffer.from(b64, 'base64'));
          if (!saved) return conflict(`${side}#${name}`);
          addImage(`${side}#${name}`, saved);
        }
      } else {
        missing.push({ kind: side, reason: '仅取图来源不含可提取图片，已跳过正文' });
      }
      continue;
    }

    const bytes = fs.readFileSync(abs);
    if (kind === 'system') {
      supply({
        origin: name, bytes, id: key, kind: 'system', role: ent.role ?? null, ticket: ent.ticket ?? null, title: ent.title ?? null,
        revision: ent.revision ?? null, authority: ent.authority ?? null, source_kind: ent.source_kind ?? 'system', reused: true,
      });
    } else {
      // 直放件保留它在单目录里的相对位置，随附图才接得上
      supply({ origin: name, bytes, id: key, kind: 'local', source_kind: 'local_document' });
      for (const i of images) supply({ origin: i.name, bytes: fs.readFileSync(i.abs), id: `direct:${i.rel}`, kind: 'local' });
    }
  }

  if (sel.receipt) {
    if (rows.some(r => r.key.startsWith('system:'))) {
      batchMeta.remote_baseline = sel.receipt.remote_baseline ?? null;
      batchMeta.baseline_gap = sel.receipt.baseline_gap ?? null;
      batchMeta.fetched_at = sel.receipt.fetched_at ?? null;
      batchMeta.parent_no = sel.receipt.parentNo ?? null;
      batchMeta.rr_no = sel.receipt.rrNo ?? null;
      missing.push(...(sel.receipt.missing ?? []));
    }
    for (const rv of sel.receipt.reviews ?? []) {
      const at = rv?.path ?? rv?.saved;
      if (!at || !rv.sha256) continue;
      // 同名回稿可能来自不同目录，按它在本批里的相对位置放
      const rel = path.posix.relative(posix(sel.receipt.batch_dir ?? ''), posix(at)).replace(/^(?:remote-[^/]+|originals)\//, '');
      let copied = null;
      try { copied = copyBatchFile(projectRoot, materialDirAbs, `reviews/${rel}`, resolveAuthorizedPath(projectRoot, [source.featureRoot], at), rv.sha256); } catch { /* 记入缺口 */ }
      if (copied) batchMeta.reviews.push({ origin: rv.origin ?? rel, path: copied.path, sha256: copied.sha256 });
      else missing.push({ kind: `review:${rel}`, reason: '回流件没能留存到本批，正式材料不受影响' });
    }
  }

  if (!files.length) {
    if (!rows.length && excluded.size) return { error: makeWaiting('source_all_excluded', '本轮所有候选材料均已明确排除，未扩大范围，请补充适用材料或调整本轮选择后继续。') };
    const why = pubOnlyPaths.length ? '只选定了仅供成文的件' : extraImages.length ? '只选定了图片' : missing.length ? `没有可用的工程正文（${missing.map(m => `${m.kind}: ${m.reason}`).join('；')}）` : '确认集合为空';
    return { error: makeWaiting('source_empty', `本轮${why}，缺少承载工程决定的可读正文，未退回整目录扫描；请补充工程正文或调整用途。`) };
  }

  // 用户说明不要的图和已排除的件，正文引用到也不算缺
  const dropped = new Set([...droppedImages(sel.image_decisions), ...[...excluded].map(k => k.replace(/^local:/, 'inbox/').replace(/^direct:/, ''))]
    .map(p => (p.startsWith('inbox/') ? `local-supplements/${p.slice('inbox/'.length)}` : `direct/${p}`)));
  const built = readBatch(projectRoot, materialDirAbs, files, batchMeta, { dropped });
  if (extraImages.length) built.images.push(...extraImages);
  return { mode: 'handled', batch: built, pubOnlyPaths };
}

/**
 * 忠实按自然段落/标题边界拆分超过 256 KiB 的可读 Markdown，不破坏代码块且不截断任何字节。
 */
function splitOversizedMarkdown(text, maxBytes) {
  const rawLines = text.split(/(?<=\n)/);
  const blocks = [];
  let current = '';
  let inFence = false;
  let fenceChar = '';
  let fenceLen = 0;

  const flush = () => {
    if (current) {
      blocks.push(current);
      current = '';
    }
  };

  for (const line of rawLines) {
    const trimmed = line.replace(/\r?\n$/, '');
    const fenceMatch = /^ {0,3}(`{3,}|~{3,})/.exec(trimmed);
    if (!inFence) {
      if (fenceMatch) {
        flush();
        inFence = true;
        fenceChar = fenceMatch[1][0];
        fenceLen = fenceMatch[1].length;
        current += line;
        continue;
      }
      if (/^#{1,6}\s/.test(trimmed) && current) {
        flush();
      }
      current += line;
      if (trimmed === '') {
        flush();
      }
    } else {
      current += line;
      const closeRe = new RegExp(`^ {0,3}${fenceChar}{${fenceLen},}\\s*$`);
      if (closeRe.test(trimmed)) {
        inFence = false;
        flush();
      }
    }
  }
  flush();

  const chunks = [];
  let buf = '';
  let bufBytes = 0;
  for (const block of blocks) {
    const bBytes = Buffer.byteLength(block, 'utf8');
    if (bBytes > maxBytes) return null;
    if (buf && bufBytes + bBytes > maxBytes) {
      chunks.push(buf);
      buf = block;
      bufBytes = bBytes;
    } else {
      buf += block;
      bufBytes += bBytes;
    }
  }
  if (buf) chunks.push(buf);
  if (chunks.length < 2 || chunks.join('') !== text) return null;
  if (chunks.some(c => Buffer.byteLength(c, 'utf8') > maxBytes)) return null;
  return chunks;
}

export default async function fetchSource(ctx) {
  try {
    const projectRootRaw = String(ctx?.project_root ?? '').trim();
    const blueprintId = String(ctx?.blueprint_id ?? '').trim();
    const componentId = String(ctx?.component_id ?? '').trim();
    const materialDirRaw = String(ctx?.material_dir ?? '').trim();
    const pluginId = String(ctx?.plugin_id ?? 'devops').trim() || 'devops';
    if (!projectRootRaw || !blueprintId || !componentId || !materialDirRaw) {
      return makeWaiting(
        'invalid_action_input',
        '取材动作缺少必填字段（project_root / blueprint_id / component_id / material_dir），请由宿主规范签发后重试。',
      );
    }
    const projectRoot = path.resolve(projectRootRaw);
    const materialDirAbs = resolveAuthorizedPath(projectRoot, [projectRoot], materialDirRaw);
    fs.mkdirSync(materialDirAbs, { recursive: true });

    const resolved = resolveAcquireSource(ctx, projectRoot);
    if (resolved.error) return resolved.error;

    const sameTurn = resolveSameTurnSelection(projectRoot, materialDirAbs, resolved.source, ctx);
    if (sameTurn.error) return sameTurn.error;
    const batch = sameTurn.mode === 'handled'
      ? sameTurn.batch
      : acquire({ ...resolved.source, kind: resolved.source.allowNetwork ? 'system' : 'local' }, materialDirAbs, { allowedRoots: [materialDirAbs] });
    const explicitPubOnlyPaths = sameTurn.pubOnlyPaths ?? [];
    if (!batch.ok) {
      return makeWaiting(batch.reason || 'source_fetch_failed', batch.unlock_condition || '外部来源拉取失败，请核对单号与对接层后重试。', batch);
    }

    const failed = batch.missing.filter(row => row.status === 'failed');
    if (failed.length) return makeWaiting('source_fetch_failed', failed.map(row => row.reason).join('、'));
    // 只取件时把本单读得到的都交出，读不了的列缺；按选择办理时选中的件必须读得全
    const listOnly = sameTurn.mode === 'direct_acquire' && Boolean(resolved.source.featureRoot) && !resolved.source.allowNetwork;
    const unreadable = [];
    const oversized = [];
    const maintenanceGaps = [];
    const readableItems = [];
    for (const item of batch.items ?? []) {
      const formality = item.authority?.formality ?? 'unspecified';
      if (!['formal_requirement', 'non_formal_maintenance', 'unspecified'].includes(formality)) {
        throw new Error('请渠道核实该件正式性：' + item.origin);
      }
      const isMaintenanceAux = formality === 'non_formal_maintenance';
      if (item.status !== 'ok' || !item.readable_path) {
        const msg = `${item.origin}（${item.error || '无法提取可读正文'}）`;
        if (isMaintenanceAux) maintenanceGaps.push({ kind: item.origin, reason: `维护辅助件不可读：${msg}` });
        else if (listOnly) continue;
        else unreadable.push(msg);
        continue;
      }
      const abs = resolveAuthorizedPath(projectRoot, [materialDirAbs], item.readable_path);
      const size = fs.statSync(abs).size;
      if (size > MAX_READABLE_BYTES) {
        const fullText = fs.readFileSync(abs, 'utf8');
        const parts = splitOversizedMarkdown(fullText, MAX_READABLE_BYTES);
        if (parts) {
          const baseDir = path.dirname(abs);
          parts.forEach((partText, idx) => {
            const partBuf = Buffer.from(partText, 'utf8');
            const partName = `part-${String(idx + 1).padStart(2, '0')}.md`;
            const partAbs = resolveAuthorizedPath(projectRoot, [materialDirAbs], path.join(baseDir, partName));
            fs.writeFileSync(partAbs, partBuf);
            readableItems.push({
              ...item,
              readable_path: relDisplay(projectRoot, partAbs),
              readable_sha256: sha256Hex(partBuf),
              actual_bytes: partBuf.length,
              split_part: idx + 1,
              split_total: parts.length,
            });
          });
          continue;
        }
        const msg = `${item.origin}（${size} 字节，无法按自然边界忠实拆分）`;
        if (isMaintenanceAux) maintenanceGaps.push({ kind: item.origin, reason: `维护辅助件超过 256KiB 上限且不可忠实拆分：${msg}` });
        else oversized.push(msg);
        continue;
      }
      readableItems.push({ ...item, actual_bytes: size });
    }

    if (oversized.length) {
      return makeWaiting(
        'source_too_large',
        `本单来源转换后超过 256KiB 单文件上限（${oversized.join('；')}），无法完整读取其中验收条件；请提供完整可读拆分稿后继续。`,
      );
    }
    if (unreadable.length) {
      return makeWaiting(
        'source_unreadable',
        `本单来源无法提取完整可读正文（${unreadable.join('；')}），无法核实其中验收条件；请提供完整可读文本稿后续办。`,
      );
    }
    if (!readableItems.length) {
      if (maintenanceGaps.length) {
        return makeWaiting(
          'source_too_large',
          `无可用主件可承接本次交付，且维护件不可用（${maintenanceGaps.map(g => g.reason).join('；')}）。`,
        );
      }
      return makeWaiting(
        'source_empty',
        '本次取材未取得任何可读需求正文，无法建立蓝图来源绑定；请核对单号或补充可读需求材料后续办。',
      );
    }

    const usedIds = new Set();
    const manifestItems = readableItems.map((item, idx) => {
      const baseItemId = makeStableItemId(item, idx, usedIds);
      const itemId = item.split_part ? `${baseItemId}-p${String(item.split_part).padStart(2, '0')}` : baseItemId;
      usedIds.add(itemId);
      const sourceRef = String(item.readable_path).replace(/\\/g, '/');
      const sourceSha = `sha256:${item.readable_sha256}`;
      const rev = typeof item.revision === 'string' && item.revision.trim() ? item.revision.trim() : null;
      const isDocx = String(item.original_path ?? '').toLowerCase().endsWith('.docx');
      const formality = item.authority?.formality ?? 'unspecified';
      const provenance = {
        source_kind: item.source_kind || 'local_document',
        source_ref: sourceRef,
        ...(rev ? { source_revision: rev } : {}),
        observed_at: batch.acquired_at,
        evidence_strength: 'observed',
        extraction_method: isDocx ? 'docx-to-markdown' : (item.kind === 'system' ? 'requirement-system-fetch' : 'local-source-acquire'),
      };
      const originName = String(item.origin ?? path.posix.basename(item.original_path || sourceRef)).replace(/\\/g, '/');
      const originBytes = Number.isInteger(item.original_bytes)
        ? item.original_bytes
        : (item.original_path
          ? fs.statSync(resolveAuthorizedPath(projectRoot, [materialDirAbs], item.original_path)).size
          : item.actual_bytes);
      const originImages = [];
      const seenOriginImgs = new Set();
      for (const asset of item.assets ?? []) {
        const assetPath = String(asset?.path ?? '').replace(/\\/g, '/');
        if (!assetPath || seenOriginImgs.has(assetPath)) continue;
        seenOriginImgs.add(assetPath);
        originImages.push({
          source: String(asset.origin ?? path.posix.basename(assetPath)).replace(/\\/g, '/'),
          path: assetPath,
          sha256: `sha256:${asset.sha256}`,
        });
      }
      originImages.sort((a, b) => a.path.localeCompare(b.path));
      // 可读稿可能转换过或改过链接，原件位置单独给出，各分片共用同一份
      const originInfo = {
        name: originName,
        ...(item.original_path ? { path: relDisplay(projectRoot, resolveAuthorizedPath(projectRoot, [materialDirAbs], item.original_path)) } : {}),
        sha256: `sha256:${item.original_sha256}`,
        bytes: originBytes,
        ...(item.split_part ? { part: item.split_part, total_parts: item.split_total } : {}),
        ...(originImages.length ? { images: originImages } : {}),
      };
      return {
        item_id: itemId,
        kind: 'requirement',
        source_ref: sourceRef,
        ...(rev ? { source_revision: rev } : {}),
        source_sha256: sourceSha,
        provenance,
        authority: {
          owner: item.authority?.owner || item.ticket || item.origin,
          formality,
        },
        origin: originInfo,
      };
    });

    const linkedAssetPaths = new Set(
      readableItems.flatMap(it => (it.assets ?? []).map(a => String(a?.path ?? '').replace(/\\/g, '/')).filter(Boolean)),
    );
    const standaloneImages = [];
    const seenStandalone = new Set();
    for (const img of batch.images ?? []) {
      const rel = String(img?.path ?? '').replace(/\\/g, '/');
      if (!rel || linkedAssetPaths.has(rel) || seenStandalone.has(rel)) continue;
      seenStandalone.add(rel);
      standaloneImages.push({
        source: String(img.origin ?? path.posix.basename(rel)).replace(/\\/g, '/'),
        path: rel,
        sha256: `sha256:${img.sha256}`,
        ...(Number.isInteger(img.bytes) ? { bytes: img.bytes } : {}),
      });
    }
    standaloneImages.sort((a, b) => a.path.localeCompare(b.path));

    const manifestAbs = resolveAuthorizedPath(
      projectRoot,
      [materialDirAbs],
      path.join(materialDirAbs, 'requirement-source-materialization.json'),
    );
    if (fs.existsSync(manifestAbs)) return makeWaiting('batch_occupied', '请宿主核对已有批次或重新签发空目录。');
    const manifestDoc = {
      artifact: 'requirement-source-materialization@1',
      blueprint_id: blueprintId,
      component_id: componentId,
      producer: {
        provider_id: STABLE_ID_RE.test(pluginId) ? pluginId : 'devops',
        materialized_at: batch.acquired_at,
      },
      items: manifestItems,
      standalone_images: standaloneImages,
    };
    atomicWriteJson(manifestAbs, manifestDoc, { root: projectRoot, allowedRoots: [materialDirAbs] });

    const itemRefFiles = new Set([relDisplay(projectRoot, manifestAbs), ...manifestItems.map(it => it.source_ref.split('#')[0])]);
    const auxSet = new Set();
    for (const img of batch.images) {
      const rel = String(img?.path ?? '').replace(/\\/g, '/');
      if (!rel || itemRefFiles.has(rel)) continue;
      const abs = resolveAuthorizedPath(projectRoot, [materialDirAbs], rel);
      const st = fs.lstatSync(abs, { throwIfNoEntry: false });
      if (!st || st.isSymbolicLink() || !st.isFile() || st.nlink !== 1 || !img.bytes) return makeWaiting('source_unreadable', '本次图片不可读：' + rel);
      auxSet.add(relDisplay(projectRoot, abs));
    }
    const materialSources = [...auxSet].sort(cmpStr);

    const pubSet = new Set();
    const tryAddPubSource = (rawRel) => {
      const norm = String(rawRel ?? '').replace(/\\/g, '/');
      if (!norm || itemRefFiles.has(norm) || auxSet.has(norm)) return;
      const abs = resolveAuthorizedPath(projectRoot, [materialDirAbs], norm);
      const st = fs.lstatSync(abs, { throwIfNoEntry: false });
      if (!st || st.isSymbolicLink() || !st.isFile() || st.nlink !== 1) return;
      const disp = relDisplay(projectRoot, abs);
      if (!itemRefFiles.has(disp) && !auxSet.has(disp)) pubSet.add(disp);
    };
    for (const item of readableItems) {
      if (String(item.original_path ?? '').toLowerCase().endsWith('.docx')) {
        tryAddPubSource(item.original_path);
      }
    }
    for (const p of explicitPubOnlyPaths) tryAddPubSource(p);
    const publicationSources = [...pubSet].sort(cmpStr);

    if (!fs.existsSync(manifestAbs)) {
      return makeWaiting('source_acquisition_error', '物化清单未能落盘至授权批次目录');
    }
    for (const srcRel of [...materialSources, ...publicationSources]) {
      const srcAbs = resolveAuthorizedPath(projectRoot, [materialDirAbs], srcRel);
      if (!fs.existsSync(srcAbs)) return makeWaiting('source_acquisition_error', `批次材料未落盘在本批：${srcRel}`);
    }

    const gaps = [...batch.missing, ...maintenanceGaps];
    if (batch.baseline_gap) gaps.push({ kind: 'remote_baseline', reason: batch.baseline_gap });
    const result = {
      status: 'success',
      materialization: relDisplay(projectRoot, manifestAbs),
      ...(materialSources.length ? { material_sources: materialSources } : {}),
      ...(publicationSources.length ? { publication_sources: publicationSources } : {}),
      ...(batch.mode === 'system' && batch.remote_baseline ? { remote_baseline: batch.remote_baseline } : {}),
      ...(gaps.length ? { missing_materials: gaps } : {}),
    };
    return result;
  } catch (err) {
    return makeWaiting('source_acquisition_error', `来源取材执行异常：${String(err?.message ?? err)}`);
  }
}

if (process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  const raw = fs.readFileSync(0, 'utf8');
  let ctx = {};
  try {
    ctx = JSON.parse(raw || '{}');
  } catch {
    process.stdout.write(`${JSON.stringify(makeWaiting('invalid_stdin_json', 'stdin 输入不是合法 JSON，请由宿主规范调用。'))}\n`);
    process.exit(0);
  }
  fetchSource(ctx).then((out) => {
    process.stdout.write(`${JSON.stringify(out)}\n`);
  }).catch((err) => {
    process.stdout.write(`${JSON.stringify(makeWaiting('source_acquisition_error', String(err?.message ?? err)))}\n`);
  });
}
