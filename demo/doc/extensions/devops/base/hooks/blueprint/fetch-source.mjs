#!/usr/bin/env node
/**
 * 外部取材动作（binding: `blueprint-fetch-source`, at: `component-design.before_source_binding@1`）。
 *
 * - 输入载荷：`{ project_root, plugin_id, locator, request_ref, blueprint_id, component_id, material_dir }`；
 * - 所有写入严格限定在宿主传入的 `material_dir` 内（经 `resolveAuthorizedPath` 强制约束）；
 * - 显式独立目录（`local:`）按目录读取；按单请求区分系统单与本地单，绝不在选择缺失、身份不符或全部排除时退回整目录扫描；
 * - 系统回执件与本地补件走同一按件身份、版本与用途分派（工程正文 → `materialization`，辅助图 → `material_sources`，出版查阅 → `publication_sources`）；
 * - 任一承载本单决定的可读非图片单件 > 262144 字节（256 KiB）或转换/读取失败时返回合法 `waiting`，不截断、不伪报 `success`。
 */
import * as fs from 'node:fs';
import * as path from 'node:path';
import { fileURLToPath } from 'node:url';
import {
  atomicWriteJson, CU_PREFIX, isSystemRequirement, isValidFeatureId, plainFeatureRoot,
  relDisplay, resolveAuthorizedPath, sha256Hex,
} from '../shared/paths.mjs';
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

/** 严格区分显式独立目录（local:）、系统单（AR*）与普通本地单；拒绝 CU 编码冒充外部定位符。 */
function resolveAcquireSource(ctx, projectRoot) {
  const locator = String(ctx?.locator ?? '').trim();
  const blueprintId = String(ctx?.blueprint_id ?? '').trim();
  if (!locator) {
    return { error: makeWaiting('missing_locator', '原请求缺少外部来源定位符 locator，请明确单号或本地来源路径后继续。') };
  }
  if (locator.startsWith('local:')) {
    const rel = locator.slice('local:'.length).trim();
    const abs = resolveAuthorizedPath(projectRoot, [projectRoot], rel);
    return {
      source: {
        sourceKind: 'explicit_dir',
        projectRoot,
        feature: blueprintId || path.basename(abs),
        locator,
        kind: 'local',
        sourceDir: abs,
        allowNetwork: false,
      },
    };
  }
  if (locator.startsWith(CU_PREFIX)) {
    return { error: makeWaiting('invalid_locator', `取材动作不接受施工单位编码（${locator}）冒充外部来源定位符，请传真实单号或本地来源。`) };
  }
  if (isSystemRequirement(locator)) {
    const fRoot = plainFeatureRoot(projectRoot, locator);
    return {
      source: {
        sourceKind: 'system_ticket',
        projectRoot,
        feature: locator,
        locator,
        kind: 'system',
        featureRoot: fRoot,
        allowNetwork: true,
      },
    };
  }
  if (isValidFeatureId(locator)) {
    const fRoot = plainFeatureRoot(projectRoot, locator);
    const inboxDir = path.join(fRoot, 'inbox');
    const materialsPath = path.join(fRoot, 'AR', 'story-src', 'materials.json');
    if (fs.existsSync(inboxDir) || fs.existsSync(materialsPath)) {
      return {
        source: {
          sourceKind: 'local_ticket',
          projectRoot,
          feature: locator,
          locator,
          kind: 'local',
          featureRoot: fRoot,
          allowNetwork: false,
        },
      };
    }
  }
  return { error: makeWaiting('invalid_locator', '请指明外部单号或已存在的本地单号，本地原件由原请求直接读取。') };
}

/** 判断单条后续用户消息是否明确要求刷新/重取（排除“不要重新拉取”“不用刷新”等否定表述）。 */
function isAffirmativeRefreshMessage(text) {
  const stripped = String(text ?? '')
    .replace(/(?:不要|不用|无需|别|勿|不再|不必|禁止|不能|不)\s*(?:再|去|进行|执行)?\s*(?:重取|重新拉取|重新获取|刷新来源|刷新|换新版|强制刷新|重拉)/g, ' ');
  return /(?:重取|重新拉取|重新获取|刷新来源|换新版|强制刷新)/.test(stripped);
}

function readRequestIdentity(projectRoot, requestRef, ctx = null) {
  const ctxSourceOnly = ctx?.source_only === true;
  const raw = String(requestRef ?? '').trim();
  if (!raw) {
    return ctxSourceOnly
      ? { session_ref: null, user_id: null, source_only: true, user_messages: [], hasRefreshRequest: () => false }
      : null;
  }
  let reqAbs;
  try {
    reqAbs = resolveAuthorizedPath(projectRoot, [projectRoot], raw);
  } catch {
    return ctxSourceOnly
      ? { session_ref: null, user_id: null, source_only: true, user_messages: [], hasRefreshRequest: () => false }
      : null;
  }
  if (!fs.existsSync(reqAbs) || !fs.statSync(reqAbs).isFile()) {
    return ctxSourceOnly
      ? { session_ref: null, user_id: null, source_only: true, user_messages: [], hasRefreshRequest: () => false }
      : null;
  }
  let doc;
  try {
    doc = JSON.parse(fs.readFileSync(reqAbs, 'utf8'));
  } catch {
    return ctxSourceOnly
      ? { session_ref: null, user_id: null, source_only: true, user_messages: [], hasRefreshRequest: () => false }
      : null;
  }
  const intake = doc?.intake_context ?? {};
  const sessionRef = intake.session_ref ?? intake.design_intent?.evidence?.session_ref ?? null;
  const userId = intake.user?.id ?? intake.design_intent?.evidence?.user_id ?? null;
  const sourceOnly = ctxSourceOnly || intake.design_intent?.source_only === true || doc?.design_intent?.source_only === true;
  const userMessages = Array.isArray(intake.user_messages)
    ? intake.user_messages
    : (intake.user ? [intake.user] : []);
  const hasRefreshRequest = (sinceUserId) => {
    const idx = sinceUserId ? userMessages.findIndex(m => m?.id === sinceUserId) : -1;
    const after = idx >= 0 ? userMessages.slice(idx + 1) : userMessages.filter(m => m?.id !== sinceUserId);
    return after.some(m => isAffirmativeRefreshMessage(m?.text));
  };
  return { session_ref: sessionRef, user_id: userId, source_only: sourceOnly, user_messages: userMessages, hasRefreshRequest };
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

function buildExcludedMatcher(sel) {
  const keys = new Set();
  for (const ex of sel.excluded ?? []) {
    const p = posix(String(ex?.path ?? '').trim()).replace(/^inbox\//, '');
    if (p) keys.add(p);
    if (ex?.id) keys.add(String(ex.id));
  }
  for (const ent of sel.selected_items ?? []) {
    if (ent?.usage === 'excluded') {
      const p = posix(String(ent?.path ?? '').trim()).replace(/^inbox\//, '');
      if (p) keys.add(p);
      if (ent?.id) keys.add(String(ent.id));
    }
  }
  return {
    size: keys.size,
    has(item) {
      if (!item) return false;
      const p = posix(String(item.path ?? item.origin ?? '').trim()).replace(/^inbox\//, '');
      if (p && keys.has(p)) return true;
      if (item.id && keys.has(String(item.id))) return true;
      return false;
    },
  };
}

/**
 * 解析按单同轮材料确认集合：
 * - 显式目录（explicit_dir）不走按单选择，直接按目录读取；
 * - 按单存在损坏清单、身份不符、缺必要选择（本地单）或全部排除时返回明确 waiting，绝不静默退回整目录扫描或重拉；
 * - 系统回执件与本地补件走同一按件身份、版本与用途分派，每件保留自身 kind 与出处。
 */
function resolveSameTurnSelection(projectRoot, materialDirAbs, source, reqIdentity) {
  if (source.sourceKind === 'explicit_dir') return { mode: 'direct_acquire' };

  const matPath = path.join(source.featureRoot, 'AR', 'story-src', 'materials.json');
  const matExists = fs.existsSync(matPath);
  let manifest = null;
  if (matExists) {
    try {
      manifest = JSON.parse(fs.readFileSync(matPath, 'utf8'));
    } catch (err) {
      return { error: makeWaiting('source_selection_unreadable', `材料索引不可读（${err.message}），未回退扫描整目录，请修复后继续。`) };
    }
  }
  const sel = manifest?.notes?.source_selection && typeof manifest.notes.source_selection === 'object'
    ? manifest.notes.source_selection
    : null;

  // 纯取件系统请求（source_only）不继承旧会话本地选择，直接按系统单拉取
  if (source.sourceKind === 'system_ticket' && reqIdentity?.source_only === true) {
    return { mode: 'direct_acquire' };
  }

  // 无确认记录时：本地单禁止无选择整目录扫描；系统单在无历史选择时按原生首轮直接拉取
  if (!sel) {
    if (source.sourceKind === 'local_ticket') {
      return {
        error: makeWaiting(
          'source_selection_required',
          `本地单 ${source.feature} 尚未完成本轮材料盘点与确认，未扫描整目录；请先运行 story-cli status/import 确认本次范围。`,
        ),
      };
    }
    return { mode: 'direct_acquire' };
  }

  // 已有选择记录：必须核实本次请求身份与选择一致
  const sessionBase = s => String(s ?? '').split('#', 1)[0];
  const sameLocator = sel.locator === source.locator;
  const exactSession = Boolean(reqIdentity?.session_ref && sel.session_ref === reqIdentity.session_ref);
  const sameSessionFile = Boolean(sel.session_ref && reqIdentity?.session_ref && sessionBase(sel.session_ref) === sessionBase(reqIdentity.session_ref));
  const userMatched = Boolean(reqIdentity?.user_id && (sel.user_id === reqIdentity.user_id || reqIdentity.user_messages.some(m => m?.id === sel.user_id)));

  if (!reqIdentity?.session_ref || !reqIdentity?.user_id || !sameLocator || !userMatched || (!exactSession && !sameSessionFile)) {
    return {
      error: makeWaiting(
        'selection_identity_mismatch',
        `本单已存在的材料确认记录不属于当前会话或请求，未继承旧选择且未退回整目录扫描；请在本轮重新确认材料范围。`,
      ),
    };
  }

  const explicitRefresh = reqIdentity.hasRefreshRequest(sel.user_id);
  const excluded = buildExcludedMatcher(sel);
  const receiptItemsByOrigin = new Map();
  if (sel.receipt?.items) {
    for (const r of sel.receipt.items) {
      if (r?.origin) receiptItemsByOrigin.set(r.origin, r);
    }
  }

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

  const files = [];
  const pubOnlyPaths = [];
  const extraImages = [];
  let usedSystemReceipt = false;
  let sawAnySystemSelected = false;

  // 若系统单且本次要求显式刷新：先重拉最新系统批，再按本轮用途与排除规则筛选
  const systemUsageOverrides = new Map();
  for (const ent of sel.selected_items ?? []) {
    if (ent?.from_receipt && ent?.path) {
      systemUsageOverrides.set(ent.path, ent.usage || 'engineering');
    }
  }

  if (source.sourceKind === 'system_ticket' && explicitRefresh) {
    const fresh = acquire(source, materialDirAbs, { allowedRoots: [materialDirAbs] });
    if (!fresh.ok) return { mode: 'handled', batch: fresh, pubOnlyPaths };
    const keptSystemFiles = [];
    for (const item of fresh.items ?? []) {
      const origin = item.origin;
      const usage = systemUsageOverrides.get(origin) ?? 'engineering';
      if (usage === 'excluded' || excluded.has({ path: origin, id: item.id })) continue;
      const origAbs = resolveAuthorizedPath(projectRoot, [materialDirAbs], item.original_path);
      if (usage === 'publication_only') {
        const copied = copyBatchFile(projectRoot, materialDirAbs, `publication/system/${origin}`, origAbs, item.original_sha256);
        if (!copied) return { error: makeWaiting('source_changed_after_confirmation', `系统出版查阅件校验失败：${origin}`) };
        pubOnlyPaths.push(copied.path);
        continue;
      }
      keptSystemFiles.push(item);
    }
    fresh.items = keptSystemFiles;
    usedSystemReceipt = true;
    // 合并本轮已核本地补件（仅非 from_receipt）
    for (const ent of sel.selected_items ?? []) {
      if (!ent || ent.from_receipt || excluded.has(ent) || ent.usage === 'excluded') continue;
      const relKey = posix(String(ent.path ?? '').replace(/^inbox\//, ''));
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
        kind: 'local',
        source_kind: 'local_document',
      });
    }
    if (files.length || extraImages.length) {
      const extra = readBatch(projectRoot, materialDirAbs, files, {
        ...batchMeta, mode: 'local', items: [], images: [], originals: [], reviews: [], missing: [],
      });
      fresh.items.push(...extra.items);
      fresh.images.push(...extra.images, ...extraImages);
      fresh.originals.push(...extra.originals);
      fresh.missing.push(...extra.missing);
    }
    if (!fresh.items.length && !fresh.images.length && !pubOnlyPaths.length) {
      return {
        error: makeWaiting(
          excluded.size > 0 ? 'source_all_excluded' : 'source_empty',
          excluded.size > 0
            ? '本轮刷新后所有候选材料均已明确排除，未扩大范围，请调整确认集合后继续。'
            : '本轮刷新后未保留任何有效来源材料，请重新确认范围。',
        ),
      };
    }
    return { mode: 'handled', batch: fresh, pubOnlyPaths };
  }

  // 非刷新同轮路径：系统回执件与本地补件走同一按件分派，逐件校验身份、字节摘要与用途
  if (source.sourceKind === 'system_ticket' && sel.receipt) {
    if (sel.receipt.reqNo !== source.feature) {
      return { error: makeWaiting('source_changed_after_confirmation', '本轮登记的系统回执单号与当前请求不符，请回原请求重新核对来源。') };
    }
  }

  for (const ent of sel.selected_items ?? []) {
    if (!ent || excluded.has(ent) || ent.usage === 'excluded') continue;
    const usage = ent.usage || 'engineering';
    if (ent.from_receipt) {
      sawAnySystemSelected = true;
      const recIt = receiptItemsByOrigin.get(ent.path) ?? null;
      const origPath = ent.original_path ?? recIt?.original_path ?? null;
      const wantSha = ent.original_sha256 ?? recIt?.original_sha256 ?? null;
      if (!origPath || !wantSha) {
        return { error: makeWaiting('source_changed_after_confirmation', `系统回执项缺少原件路径或摘要：${ent.path}`) };
      }
      let abs;
      try {
        abs = resolveAuthorizedPath(projectRoot, [source.featureRoot], origPath);
      } catch {
        return { error: makeWaiting('source_changed_after_confirmation', `系统回执原件路径越界：${origPath}`) };
      }
      if (!fs.existsSync(abs) || !fs.statSync(abs).isFile()) {
        return { error: makeWaiting('source_changed_after_confirmation', `本轮系统回执原件已缺失：${ent.path}`) };
      }
      const bytes = fs.readFileSync(abs);
      if (sha256Hex(bytes) !== wantSha) {
        return { error: makeWaiting('source_changed_after_confirmation', `本轮系统回执原件在确认后发生变化：${ent.path}`) };
      }
      if (usage === 'publication_only') {
        const copied = copyBatchFile(projectRoot, materialDirAbs, `publication/system/${ent.path}`, abs, wantSha);
        if (!copied) return { error: makeWaiting('source_changed_after_confirmation', `系统出版查阅件校验失败：${ent.path}`) };
        pubOnlyPaths.push(copied.path);
        continue;
      }
      usedSystemReceipt = true;
      files.push({
        origin: ent.path,
        bytes,
        id: ent.id || (recIt?.role && recIt?.ticket ? `system:${recIt.role}:${recIt.ticket}` : `system:${ent.path}`),
        kind: 'system',
        role: ent.role ?? recIt?.role ?? null,
        ticket: ent.ticket ?? recIt?.ticket ?? null,
        title: ent.title ?? recIt?.title ?? null,
        revision: ent.revision ?? recIt?.revision ?? null,
        authority: ent.authority ?? recIt?.authority ?? null,
        source_kind: ent.source_kind ?? recIt?.source_kind ?? recIt?.role ?? 'system',
        reused: true,
      });
      continue;
    }

    const relKey = posix(String(ent.path ?? '').replace(/^inbox\//, ''));
    if (!relKey) continue;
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
    if (usage === 'publication_only') {
      const copied = copyBatchFile(projectRoot, materialDirAbs, `publication/${relKey}`, origCandidate, ent.original_sha256);
      if (!copied) return { error: makeWaiting('source_changed_after_confirmation', `出版查阅件校验失败：${relKey}`) };
      pubOnlyPaths.push(copied.path);
      continue;
    }
    if (usage === 'images_only' || ent.class === 'IMAGES') {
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
      kind: 'local',
      source_kind: 'local_document',
    });
  }

  if (source.sourceKind === 'system_ticket' && sel.receipt && (usedSystemReceipt || sawAnySystemSelected)) {
    batchMeta.remote_baseline = sel.receipt.remote_baseline ?? null;
    batchMeta.remote_attachments = sel.receipt.remote_attachments ?? null;
    batchMeta.baseline_gap = sel.receipt.baseline_gap ?? null;
    batchMeta.fetched_at = sel.receipt.fetched_at ?? null;
    batchMeta.parent_no = sel.receipt.parentNo ?? null;
    batchMeta.rr_no = sel.receipt.rrNo ?? null;
  }

  if (!files.length && !extraImages.length && !pubOnlyPaths.length) {
    return {
      error: makeWaiting(
        excluded.size > 0 ? 'source_all_excluded' : 'source_empty',
        excluded.size > 0
          ? '本轮所有候选材料均已明确排除，未扩大范围，请补充适用材料或调整本轮选择后继续。'
          : '本轮确认集合为空，未扩大范围，请先确认适用材料再继续。',
      ),
    };
  }
  if (!files.length) {
    return {
      error: makeWaiting(
        'source_empty',
        pubOnlyPaths.length && !extraImages.length
          ? '本轮仅选定了出版查阅件，缺少承载工程决定的可读正文，未退回整目录扫描；请补充工程正文或调整用途。'
          : '本轮仅选定了图片辅助资产，缺少承载工程决定的可读正文，未退回整目录扫描；请补充工程正文或调整用途。',
      ),
    };
  }

  const built = readBatch(projectRoot, materialDirAbs, files, batchMeta);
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

    const reqIdentity = readRequestIdentity(projectRoot, ctx?.request_ref, ctx);
    const sameTurn = resolveSameTurnSelection(projectRoot, materialDirAbs, resolved.source, reqIdentity);
    if (sameTurn.error) return sameTurn.error;
    const batch = sameTurn.mode === 'handled'
      ? sameTurn.batch
      : acquire(resolved.source, materialDirAbs, { allowedRoots: [materialDirAbs] });
    const explicitPubOnlyPaths = sameTurn.pubOnlyPaths ?? [];
    if (!batch.ok) {
      return makeWaiting(batch.reason || 'source_fetch_failed', batch.unlock_condition || '外部来源拉取失败，请核对单号与对接层后重试。', batch);
    }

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
