#!/usr/bin/env node
/**
 * 外部取材动作（binding: `blueprint-fetch-source`, at: `component-design.before_source_binding@1`）。
 *
 * - 输入载荷：`{ project_root, plugin_id, locator, request_ref, blueprint_id, component_id, material_dir }`；
 * - 所有写入严格限定在宿主传入的 `material_dir` 内（经 `resolveAuthorizedPath` 强制约束）；
 * - 经 `materials.acquire` 取得原件并用 `docx-svg.py` 拆出可读 `.md` 与外置图片；
 * - `materialization` 指向 `material_dir` 下单一 `requirement-source-materialization@1` JSON 文件，其 `items[]` 仅登记可读正文；
 * - 抽出的图片等辅助件进入 `material_sources`，与 `materialization.items[].source_ref` 路径交集严格为空，原始 `.docx` 不冒充可读正文；
 * - 任一承载本单决定的可读非图片单件 > 262144 字节（256 KiB）或转换/读取失败时，严禁截断或拼空清单伪报 `success`，
 *   必须返回合法 `waiting`（`reason` 匹配 `^[a-z][a-z0-9_-]{0,63}$`，`unlock_condition` 单行脱敏 `<= 500` UTF-16 代码单元）；
 * - 仅在外部系统真实拉取时附带 `remote_baseline: { revision, sha256 }`（64 位小写 hex）。
 */
import * as fs from 'node:fs';
import * as path from 'node:path';
import { fileURLToPath } from 'node:url';
import { atomicWriteJson, CU_PREFIX, isSystemRequirement, isValidFeatureId, plainFeatureRoot, relDisplay, resolveAuthorizedPath, sha256Hex } from '../shared/paths.mjs';
import { acquire, readBatch } from '../../skills/story/scripts/core/material-batch.mjs';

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
  let raw = item.kind === 'system' && item.role && item.ticket
    ? `${item.role.toLowerCase()}-${item.ticket}`
    : `src-${index + 1}-${String(item.readable_sha256 || '').slice(0, 8) || 'item'}`;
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

function resolveAcquireSource(ctx, projectRoot) {
  const locator = String(ctx?.locator ?? '').trim();
  const blueprintId = String(ctx?.blueprint_id ?? '').trim();
  if (!locator) {
    return { error: makeWaiting('missing_locator', '原请求缺少外部来源定位符 locator，请明确单号或本地来源路径后继续。') };
  }
  if (locator.startsWith('local:')) {
    const rel = locator.slice('local:'.length).trim();
    const abs = resolveAuthorizedPath(projectRoot, [projectRoot], rel);
    return { source: { projectRoot, feature: blueprintId || path.basename(abs), locator, kind: 'local', sourceDir: abs, allowNetwork: false } };
  }
  if (isSystemRequirement(locator)) {
    const fRoot = plainFeatureRoot(projectRoot, locator);
    return { source: { projectRoot, feature: locator, locator, kind: 'system', featureRoot: fRoot, allowNetwork: true } };
  }
  if (isValidFeatureId(locator) && !locator.startsWith(CU_PREFIX)) {
    const fRoot = plainFeatureRoot(projectRoot, locator);
    const inboxDir = path.join(fRoot, 'inbox');
    const materialsPath = path.join(fRoot, 'AR', 'story-src', 'materials.json');
    const hasLocalRoot = fs.existsSync(inboxDir) || fs.existsSync(materialsPath);
    if (hasLocalRoot) {
      return {
        source: {
          projectRoot, feature: locator, locator, kind: 'local',
          sourceDir: inboxDir, featureRoot: fRoot, allowNetwork: false,
        },
      };
    }
  }
  return { error: makeWaiting('invalid_locator', '请指明外部单号或已存在的本地单号，本地原件由原请求直接读取。') };
}

function readRequestIdentity(projectRoot, requestRef) {
  const raw = String(requestRef ?? '').trim();
  if (!raw) return null;
  let reqAbs;
  try {
    reqAbs = resolveAuthorizedPath(projectRoot, [projectRoot], raw);
  } catch {
    return null;
  }
  if (!fs.existsSync(reqAbs) || !fs.statSync(reqAbs).isFile()) return null;
  let doc;
  try {
    doc = JSON.parse(fs.readFileSync(reqAbs, 'utf8'));
  } catch {
    return null;
  }
  const intake = doc?.intake_context ?? {};
  const sessionRef = intake.session_ref ?? intake.design_intent?.evidence?.session_ref ?? null;
  const userId = intake.user?.id ?? intake.design_intent?.evidence?.user_id ?? null;
  const userMessages = Array.isArray(intake.user_messages)
    ? intake.user_messages
    : (intake.user ? [intake.user] : []);
  const hasRefreshRequest = (sinceUserId) => {
    const idx = sinceUserId ? userMessages.findIndex(m => m?.id === sinceUserId) : -1;
    const after = idx >= 0 ? userMessages.slice(idx + 1) : userMessages.filter(m => m?.id !== sinceUserId);
    return after.some(m => /(?:重取|重新拉取|刷新来源|换新版|强制刷新)/.test(String(m?.text ?? '')));
  };
  return { session_ref: sessionRef, user_id: userId, user_messages: userMessages, hasRefreshRequest };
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

function loadSameTurnBatch(projectRoot, materialDirAbs, source, reqIdentity) {
  if (!reqIdentity?.session_ref || !reqIdentity?.user_id || !source?.featureRoot) return null;
  const matPath = path.join(source.featureRoot, 'AR', 'story-src', 'materials.json');
  if (!fs.existsSync(matPath)) return null;
  let manifest;
  try {
    manifest = JSON.parse(fs.readFileSync(matPath, 'utf8'));
  } catch {
    return null;
  }
  const sel = manifest?.notes?.source_selection;
  if (!sel || typeof sel !== 'object') return null;
  if (sel.locator !== source.locator) return null;
  const sessionBase = s => String(s ?? '').split('#', 1)[0];
  const exactSession = sel.session_ref === reqIdentity.session_ref;
  const sameSessionFile = Boolean(sel.session_ref && reqIdentity.session_ref && sessionBase(sel.session_ref) === sessionBase(reqIdentity.session_ref));
  const userMatched = sel.user_id === reqIdentity.user_id || reqIdentity.user_messages.some(m => m?.id === sel.user_id);
  if (!userMatched || (!exactSession && !sameSessionFile)) return null;

  const explicitRefresh = reqIdentity.hasRefreshRequest(sel.user_id);
  const excludedSet = new Set((sel.excluded ?? []).map(e => posix(String(e?.path ?? '').replace(/^inbox\//, ''))));
  const files = [];
  const pubOnlyPaths = [];
  const extraImages = [];
  const batchMeta = {
    mode: source.kind === 'system' ? 'system' : 'local',
    feature: source.feature,
    resumable_feature: source.feature,
    locator: source.locator,
    acquired_at: new Date().toISOString().replace(/\.\d{3}Z$/, 'Z'),
    destination: relDisplay(projectRoot, materialDirAbs),
    items: [],
    images: [],
    originals: [],
    reviews: [],
    missing: [],
    remote_baseline: null,
  };

  let usedReceipt = false;
  if (source.kind === 'system' && sel.receipt && !explicitRefresh) {
    const rec = sel.receipt;
    if (rec.reqNo !== source.feature) {
      return { error: makeWaiting('source_changed_after_confirmation', '本轮登记的系统回执单号与当前请求不符，请回原请求重新核对来源。') };
    }
    const recItems = Array.isArray(rec.items) ? rec.items : [];
    for (const it of recItems) {
      if (!it?.original_path || !it?.original_sha256) continue;
      let abs;
      try {
        abs = resolveAuthorizedPath(projectRoot, [source.featureRoot], it.original_path);
      } catch {
        return { error: makeWaiting('source_changed_after_confirmation', `系统回执原件路径越界：${it.original_path}`) };
      }
      if (!fs.existsSync(abs) || !fs.statSync(abs).isFile()) {
        return { error: makeWaiting('source_changed_after_confirmation', `本轮系统回执原件已缺失：${it.origin}`) };
      }
      const bytes = fs.readFileSync(abs);
      if (sha256Hex(bytes) !== it.original_sha256) {
        return { error: makeWaiting('source_changed_after_confirmation', `本轮系统回执原件在确认后发生变化：${it.origin}`) };
      }
      files.push({
        origin: it.origin,
        bytes,
        id: it.role && it.ticket ? `system:${it.role}:${it.ticket}` : `system:${it.origin}`,
        role: it.role,
        ticket: it.ticket,
        title: it.title,
        revision: it.revision,
        authority: it.authority,
        source_kind: it.source_kind || it.role,
        reused: true,
      });
    }
    batchMeta.remote_baseline = rec.remote_baseline ?? null;
    batchMeta.remote_attachments = rec.remote_attachments ?? null;
    batchMeta.baseline_gap = rec.baseline_gap ?? null;
    batchMeta.fetched_at = rec.fetched_at ?? null;
    batchMeta.parent_no = rec.parentNo ?? null;
    batchMeta.rr_no = rec.rrNo ?? null;
    usedReceipt = recItems.length > 0;
  }

  for (const ent of sel.selected_items ?? []) {
    if (!ent || ent.from_receipt) continue;
    const relKey = posix(String(ent.path ?? '').replace(/^inbox\//, ''));
    if (!relKey || excludedSet.has(relKey) || ent.usage === 'excluded') continue;
    const inboxAbs = path.join(source.featureRoot, 'inbox', ...relKey.split('/'));
    const origCandidate = fs.existsSync(inboxAbs) ? inboxAbs
      : (ent.original_path ? resolveAuthorizedPath(projectRoot, [source.featureRoot], ent.original_path) : null);
    if (!origCandidate || !fs.existsSync(origCandidate) || !fs.statSync(origCandidate).isFile()) {
      return { error: makeWaiting('source_changed_after_confirmation', `已确认本地补件缺失：${relKey}，请回原请求重新核对材料。`) };
    }
    const rawBytes = fs.readFileSync(origCandidate);
    if (ent.original_sha256 && sha256Hex(rawBytes) !== ent.original_sha256) {
      return { error: makeWaiting('source_changed_after_confirmation', `已确认本地补件在确认后发生变化：${relKey}，请回原请求重新核对新版。`) };
    }
    if (ent.usage === 'publication_only') {
      const copied = copyBatchFile(projectRoot, materialDirAbs, `publication/${relKey}`, origCandidate, ent.original_sha256);
      if (!copied) return { error: makeWaiting('source_changed_after_confirmation', `出版查阅件校验失败：${relKey}`) };
      pubOnlyPaths.push(copied.path);
      continue;
    }
    if (ent.usage === 'images_only' || ent.class === 'IMAGES') {
      for (const a of ent.assets ?? []) {
        const aAbs = resolveAuthorizedPath(projectRoot, [source.featureRoot], a.path);
        const copied = copyBatchFile(projectRoot, materialDirAbs, `aux-images/${path.posix.basename(a.path)}`, aAbs, a.sha256);
        if (!copied) return { error: makeWaiting('source_changed_after_confirmation', `仅取图资产在确认后变化或缺失：${a.path}`) };
        extraImages.push({ origin: `${relKey}#${path.posix.basename(a.path)}`, path: copied.path, sha256: copied.sha256, bytes: copied.bytes, kind: 'local' });
      }
      continue;
    }
    files.push({
      origin: `local-supplements/${relKey}`,
      bytes: rawBytes,
      id: ent.id || `local:${relKey}`,
      source_kind: 'local_document',
    });
  }

  if (source.kind === 'system' && !usedReceipt) {
    // 需重新拉取远端（如用户显式要求刷新），再合并本地已确认补件
    const fresh = acquire(source, materialDirAbs, { allowedRoots: [materialDirAbs] });
    if (!fresh.ok) return { batch: fresh, pubOnlyPaths };
    if (files.length || extraImages.length) {
      const extra = readBatch(projectRoot, materialDirAbs, files, {
        ...batchMeta,
        mode: 'local',
        items: [],
        images: [],
        originals: [],
        reviews: [],
        missing: [],
      });
      fresh.items.push(...extra.items);
      fresh.images.push(...extra.images, ...extraImages);
      fresh.originals.push(...extra.originals);
      fresh.missing.push(...extra.missing);
    }
    return { batch: fresh, pubOnlyPaths };
  }

  if (!files.length && !extraImages.length && !pubOnlyPaths.length) return null;
  const built = readBatch(projectRoot, materialDirAbs, files, batchMeta);
  if (extraImages.length) built.images.push(...extraImages);
  return { batch: built, pubOnlyPaths };
}

/**
 * 忠实按自然段落/标题边界拆分超过 256 KiB 的可读 Markdown，不破坏代码块且不截断任何字节。
 * 若存在单个不可拆分的超限块（如单行 > 256 KiB）或拼接无法逐字节还原，则返回 null。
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

    const reqIdentity = readRequestIdentity(projectRoot, ctx?.request_ref);
    const sameTurn = loadSameTurnBatch(projectRoot, materialDirAbs, resolved.source, reqIdentity);
    if (sameTurn?.error) return sameTurn.error;
    const batch = sameTurn?.batch ?? acquire(resolved.source, materialDirAbs, { allowedRoots: [materialDirAbs] });
    const explicitPubOnlyPaths = sameTurn?.pubOnlyPaths ?? [];
    if (!batch.ok) {
      return makeWaiting(batch.reason || 'source_fetch_failed', batch.unlock_condition || '外部来源拉取失败，请核对单号与对接层后重试。', batch);
    }

    // 256 KiB & readability gate over every decision-bearing readable non-image item
    const failed = batch.missing.filter(row => row.status === 'failed');
    if (failed.length) return makeWaiting('source_fetch_failed', failed.map(row => row.reason).join('、'));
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
      const originInfo = {
        name: originName,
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

    // Strictly empty intersection between materialization.items[].source_ref (file part), material_sources, and publication_sources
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

    // 仅供出版查阅的独立原件：已有正式阅读件的 .docx 同批原件 + 明确指定仅出版查阅的文件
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

    // 返回 success 前核实 materialization、material_sources 与 publication_sources 均落盘在本批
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
