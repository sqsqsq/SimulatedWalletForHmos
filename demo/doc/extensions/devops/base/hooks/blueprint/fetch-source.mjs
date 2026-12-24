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
  readConfig, relDisplay, resolveAuthorizedPath, sha256Hex,
} from '../shared/paths.mjs';
import { acquire, readBatch } from '../../skills/story/scripts/core/material-batch.mjs';
import {
  DIRECT, IMG_EXTS, detectGeneratedArtifact, readMaterialManifest, runDocxSvg, validateSelectionDecision,
} from '../../skills/story/scripts/core/material-inventory.mjs';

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

/** 反查本地路径是否正好指向 `<features_dir>/<id>` 或 `<features_dir>/<id>/inbox` 单据目录别名。 */
function matchTicketDirAlias(projectRoot, absTarget) {
  const cfgRel = readConfig(projectRoot)?.paths?.features_dir;
  const dirRel = typeof cfgRel === 'string' && cfgRel.trim() ? cfgRel.trim() : 'doc/features';
  const featBaseAbs = resolveAuthorizedPath(projectRoot, [projectRoot], path.join(projectRoot, ...dirRel.split(/[\\/]/).filter(Boolean)));
  const norm = p => (process.platform === 'win32' ? p.toLowerCase() : p);
  const relLower = posix(path.relative(norm(featBaseAbs), norm(absTarget)));
  if (!relLower || relLower === '.' || relLower.startsWith('..') || path.isAbsolute(relLower)) return null;
  const segs = relLower.split('/').filter(Boolean);
  if (segs.length !== 1 && !(segs.length === 2 && segs[1] === 'inbox')) return null;
  const ticketDirAbs = segs.length === 2 ? path.dirname(absTarget) : absTarget;
  const id = path.basename(ticketDirAbs);
  if (!isValidFeatureId(id) || id.startsWith(CU_PREFIX)) return null;
  return { id, featureRoot: plainFeatureRoot(projectRoot, id) };
}

/** 核实本地单目录存在真实单据痕迹（inbox/、materials.json、AR/detail.json 或非插件生成 DIRECT 原稿）。 */
function hasLocalTicketTrace(fRoot) {
  const st = fs.lstatSync(fRoot, { throwIfNoEntry: false });
  if (!st || st.isSymbolicLink() || !st.isDirectory()) return false;
  const inboxSt = fs.lstatSync(path.join(fRoot, 'inbox'), { throwIfNoEntry: false });
  if (inboxSt && !inboxSt.isSymbolicLink() && inboxSt.isDirectory()) return true;
  if (fs.existsSync(path.join(fRoot, 'AR', 'story-src', 'materials.json'))) return true;
  const detailSt = fs.lstatSync(path.join(fRoot, 'AR', 'detail.json'), { throwIfNoEntry: false });
  if (detailSt && !detailSt.isSymbolicLink() && detailSt.isFile()) return true;
  let manifest = null;
  try { manifest = readMaterialManifest(fRoot); } catch { manifest = null; }
  for (const rel of Object.keys(DIRECT)) {
    const full = path.join(fRoot, ...rel.split('/'));
    const dSt = fs.lstatSync(full, { throwIfNoEntry: false });
    if (!dSt || dSt.isSymbolicLink() || !dSt.isFile()) continue;
    try {
      const buf = fs.readFileSync(full);
      if (!detectGeneratedArtifact(buf, manifest)) return true;
    } catch { /* 忽略不可读文件 */ }
  }
  return false;
}

/** 严格区分显式独立目录（local:）、系统单（AR*）与普通本地单；拒绝 CU 编码与单目录别名绕过。 */
function resolveAcquireSource(ctx, projectRoot, reqIdentity = null) {
  const locator = String(ctx?.locator ?? '').trim();
  const blueprintId = String(ctx?.blueprint_id ?? '').trim();
  if (!locator) {
    return { error: makeWaiting('missing_locator', '原请求缺少外部来源定位符 locator，请明确单号或本地来源路径后继续。') };
  }
  if (locator.startsWith('local:')) {
    const rel = locator.slice('local:'.length).trim();
    const abs = resolveAuthorizedPath(projectRoot, [projectRoot], rel);
    if (reqIdentity?.source_only !== true) {
      const alias = matchTicketDirAlias(projectRoot, abs);
      if (alias) {
        const isSys = isSystemRequirement(alias.id);
        return {
          source: {
            sourceKind: isSys ? 'system_ticket' : 'local_ticket',
            projectRoot,
            feature: alias.id,
            locator,
            kind: isSys ? 'system' : 'local',
            featureRoot: alias.featureRoot,
            allowNetwork: false,
            normalizedFromLocalAlias: true,
          },
        };
      }
    }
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
    if (hasLocalTicketTrace(fRoot)) {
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
  const userText = typeof intake.user?.text === 'string' && intake.user.text.trim() ? intake.user.text.trim() : null;
  const sourceOnly = intake.design_intent?.source_only === true || doc?.design_intent?.source_only === true;
  return { session_ref: sessionRef, user_id: userId, user_text: userText, source_only: sourceOnly };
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

function buildExcludedMatcher(sel) {
  const scopedKeys = new Set();
  const ids = new Set();
  const addEntry = (ent) => {
    if (!ent) return;
    const kind = ent.kind ?? (ent.from_receipt ? 'system' : null);
    const p = kind === 'direct'
      ? posix(String(ent.path ?? '').trim()).replace(/^\.\//, '')
      : posix(String(ent.path ?? '').trim()).replace(/^inbox\//, '');
    if (p && kind) scopedKeys.add(`${kind}:${p}`);
    else if (p) scopedKeys.add(`any:${p}`);
    if (ent.id) ids.add(String(ent.id));
  };
  for (const ex of sel.excluded ?? []) addEntry(ex);
  for (const ent of sel.selected_items ?? []) {
    if (ent?.usage === 'excluded') addEntry(ent);
  }
  return {
    size: scopedKeys.size + ids.size,
    has(item) {
      if (!item) return false;
      const kind = item.kind ?? (item.from_receipt ? 'system' : 'local');
      const p = kind === 'direct'
        ? posix(String(item.path ?? item.origin ?? '').trim()).replace(/^\.\//, '')
        : posix(String(item.path ?? item.origin ?? '').trim()).replace(/^inbox\//, '');
      if (item.id && ids.has(String(item.id))) return true;
      if (p && (scopedKeys.has(`${kind}:${p}`) || scopedKeys.has(`any:${p}`))) return true;
      return false;
    },
  };
}

function normalizeReviewRelKey(rv, rvRel, featureRoot, projectRoot) {
  const featRel = posix(relDisplay(projectRoot, featureRoot));
  let raw = posix(String(rv?.origin ?? '').trim());
  if (!raw) {
    raw = posix(String(rvRel ?? '').trim()).replace(/^\.\//, '');
    if (featRel && raw.startsWith(`${featRel}/`)) raw = raw.slice(featRel.length + 1);
    raw = raw.replace(/^inbox\/review\//, '').replace(/^inbox\//, '').replace(/^reviews\//, '');
  }
  const norm = path.posix.normalize(raw).replace(/^\/+/, '').replace(/^\.\//, '');
  if (!norm || norm === '.' || norm === '..' || norm.startsWith('../') || /^[A-Za-z]:/.test(norm)) {
    return null;
  }
  return norm;
}

/**
 * 解析按单同轮材料确认集合（唯一分派入口）：
 * - 显式独立目录（local:）与真实 source_only 请求保留直达；
 * - 未完成本轮确认时，系统单与本地单统一返回 waiting(source_selection_required)，外部请求次数为零；
 * - 已确认集合逐项核实身份、原件摘要，再按同一处用途分派（engineering / images_only / publication_only / excluded）。
 */
function resolveSameTurnSelection(projectRoot, materialDirAbs, source, reqIdentity) {
  if (source.sourceKind === 'explicit_dir') return { mode: 'direct_acquire' };
  if (source.sourceKind === 'system_ticket' && reqIdentity?.source_only === true && source.allowNetwork !== false) {
    return { mode: 'direct_acquire' };
  }

  const matPath = path.join(source.featureRoot, 'AR', 'story-src', 'materials.json');
  let manifest = null;
  if (fs.existsSync(matPath)) {
    try {
      manifest = JSON.parse(fs.readFileSync(matPath, 'utf8'));
    } catch (err) {
      return { error: makeWaiting('source_selection_unreadable', `材料索引不可读（${err.message}），未回退扫描整目录，请修复后继续。`) };
    }
  }
  const sel = manifest?.notes?.source_selection && typeof manifest.notes.source_selection === 'object'
    ? manifest.notes.source_selection
    : null;

  const derivedSpecs = sel && Array.isArray(sel.explicit_specs)
    ? sel.explicit_specs
    : (sel?.decision?.basis === 'origin' && sel?.decision?.choice === 'subset'
      ? [
        ...(sel.selected_items ?? []).map(it => ({
          kind: it?.kind ?? (it?.from_receipt ? 'system' : 'local'),
          path: it?.path ?? '',
          id: it?.id ?? '',
          role: it?.role ?? it?.class ?? null,
          ticket: it?.ticket ?? null,
          usage: it?.usage ?? 'engineering',
        })),
        ...(sel.excluded ?? []).map(ex => ({
          kind: ex?.kind ?? 'local',
          path: ex?.path ?? '',
          id: ex?.id ?? '',
          role: null,
          ticket: null,
          usage: 'excluded',
        })),
      ]
      : null);
  const decCheck = sel
    ? validateSelectionDecision(sel.decision, {
      feature: source.feature,
      locator: sel.locator || source.locator,
      originText: reqIdentity?.user_text ?? null,
      selectedItems: Array.isArray(sel.selected_items) ? sel.selected_items : [],
      explicitSpecs: derivedSpecs,
    })
    : { ok: false };

  if (!sel || !decCheck.ok) {
    return {
      error: makeWaiting(
        'source_selection_required',
        source.sourceKind === 'system_ticket'
          ? `需求单 ${source.feature} 尚未完成本轮材料盘点与用户确认，未直接发起外部拉取；请先执行材料盘点（operation:"inventory"），向用户展示盘点结论与两项确认选项并停等回复，收到答复后再登记本轮选择。`
          : `本地单 ${source.feature} 尚未完成本轮材料盘点与用户确认，未扫描整目录；请先执行材料盘点（operation:"inventory"），向用户展示盘点结论与两项确认选项并停等回复，收到答复后再登记本轮选择。`,
      ),
    };
  }

  const selAlias = typeof sel.locator === 'string' && sel.locator.startsWith('local:')
    ? (() => {
      try { return matchTicketDirAlias(projectRoot, resolveAuthorizedPath(projectRoot, [projectRoot], sel.locator.slice('local:'.length).trim())); } catch { return null; }
    })()
    : null;
  const sameLocator = sel.locator === source.locator
    || (Boolean(source.normalizedFromLocalAlias) && sel.locator === source.feature)
    || Boolean(selAlias && selAlias.id === source.feature);
  const exactSession = Boolean(reqIdentity?.session_ref && sel.session_ref === reqIdentity.session_ref);
  const exactUser = Boolean(reqIdentity?.user_id && sel.user_id === reqIdentity.user_id);
  if (!exactSession || !exactUser || !sameLocator) {
    return {
      error: makeWaiting(
        'selection_identity_mismatch',
        '本单已存在的材料确认记录不属于当前发起会话或请求，未继承旧选择且未退回整目录扫描；请在本轮重新确认材料范围。',
      ),
    };
  }

  if (source.sourceKind === 'system_ticket' && sel.receipt && sel.receipt.reqNo !== source.feature) {
    return { error: makeWaiting('source_changed_after_confirmation', '本轮登记的系统回执单号与当前请求不符，请回原请求重新核对来源。') };
  }

  const excluded = buildExcludedMatcher(sel);
  const receiptItemsByOrigin = new Map();
  for (const r of sel.receipt?.items ?? []) {
    if (r?.origin) receiptItemsByOrigin.set(r.origin, r);
  }

  const batchMeta = {
    mode: (source.kind === 'system' && source.allowNetwork !== false) ? 'system' : 'local',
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
  let sawAnySystemSelected = false;

  for (const ent of sel.selected_items ?? []) {
    if (!ent || excluded.has(ent) || ent.usage === 'excluded') continue;
    const isSystem = Boolean(ent.from_receipt || ent.kind === 'system');
    const isDirect = !isSystem && ent.kind === 'direct';
    const itemKind = isSystem ? 'system' : (isDirect ? 'direct' : 'local');
    const usage = ent.class === 'IMAGES' ? 'images_only' : (ent.usage || 'engineering');
    const relKey = isDirect
      ? posix(String(ent.path ?? '').trim()).replace(/^\.\//, '')
      : posix(String(ent.path ?? '').replace(/^inbox\//, ''));
    if (!relKey) continue;
    const recIt = isSystem ? (receiptItemsByOrigin.get(relKey) ?? null) : null;
    const wantSha = ent.original_sha256 ?? recIt?.original_sha256 ?? null;

    let abs = null;
    try {
      if (isSystem) {
        const origPath = ent.original_path ?? recIt?.original_path ?? null;
        if (!origPath || !wantSha) {
          return { error: makeWaiting('source_changed_after_confirmation', `系统回执项缺少原件路径或摘要：${relKey}`) };
        }
        abs = resolveAuthorizedPath(projectRoot, [source.featureRoot], origPath);
      } else if (isDirect) {
        const directAbs = path.join(source.featureRoot, ...relKey.split('/'));
        abs = resolveAuthorizedPath(projectRoot, [source.featureRoot], directAbs);
      } else {
        const inboxAbs = path.join(source.featureRoot, 'inbox', ...relKey.split('/'));
        abs = fs.existsSync(inboxAbs)
          ? resolveAuthorizedPath(projectRoot, [source.featureRoot], inboxAbs)
          : (ent.original_path ? resolveAuthorizedPath(projectRoot, [source.featureRoot], ent.original_path) : null);
      }
    } catch {
      return { error: makeWaiting('source_changed_after_confirmation', `已确认来源路径越界：${relKey}`) };
    }
    if (!abs || !fs.existsSync(abs) || !fs.statSync(abs).isFile()) {
      return { error: makeWaiting('source_changed_after_confirmation', `已确认来源原件已缺失：${relKey}，请回原请求重新核对材料。`) };
    }
    const rawBytes = fs.readFileSync(abs);
    if (wantSha && sha256Hex(rawBytes) !== wantSha) {
      return { error: makeWaiting('source_changed_after_confirmation', `已确认来源在确认后发生变化：${relKey}，请回原请求重新核对新版。`) };
    }
    if (isSystem) sawAnySystemSelected = true;

    const uniqueRel = `${itemKind}/${relKey}`;
    if (usage === 'publication_only') {
      const copied = copyBatchFile(projectRoot, materialDirAbs, `publication/${uniqueRel}`, abs, wantSha);
      if (!copied) return { error: makeWaiting('source_changed_after_confirmation', `出版查阅件校验失败：${relKey}`) };
      pubOnlyPaths.push(copied.path);
      continue;
    }

    if (usage === 'images_only') {
      const preAssets = Array.isArray(ent.assets) && ent.assets.length
        ? ent.assets
        : (Array.isArray(recIt?.assets) && recIt.assets.length ? recIt.assets : null);
      const ext = path.extname(abs).toLowerCase();
      if (preAssets) {
        for (let idx = 0; idx < preAssets.length; idx += 1) {
          const a = preAssets[idx];
          let aAbs;
          try {
            aAbs = resolveAuthorizedPath(projectRoot, [source.featureRoot], a.path);
          } catch {
            return { error: makeWaiting('source_changed_after_confirmation', `仅取图资产路径越界：${a.path}`) };
          }
          const base = path.posix.basename(posix(a.path));
          const copied = copyBatchFile(projectRoot, materialDirAbs, `aux-images/${uniqueRel}/${String(idx + 1).padStart(2, '0')}-${base}`, aAbs, a.sha256);
          if (!copied) return { error: makeWaiting('source_changed_after_confirmation', `仅取图资产在确认后变化或缺失：${a.path}`) };
          extraImages.push({ origin: `${uniqueRel}#${base}`, path: copied.path, sha256: copied.sha256, bytes: copied.bytes, kind: itemKind });
        }
      } else if (IMG_EXTS.has(ext)) {
        const copied = copyBatchFile(projectRoot, materialDirAbs, `aux-images/${uniqueRel}`, abs, wantSha);
        if (!copied) return { error: makeWaiting('source_changed_after_confirmation', `仅取图独立图片校验失败：${relKey}`) };
        extraImages.push({ origin: uniqueRel, path: copied.path, sha256: copied.sha256, bytes: copied.bytes, kind: itemKind });
      } else if (ext === '.docx') {
        let converted;
        try {
          converted = runDocxSvg(['--convert', abs, '--asset-ref', '@media']);
        } catch (err) {
          return { error: makeWaiting('source_unreadable', `仅取图文档转换失败（${relKey}）：${err.message}`) };
        }
        const mediaEntries = Object.entries(converted.media_base64 ?? {}).sort((a, b) => cmpStr(a[0], b[0]));
        if (!mediaEntries.length) {
          batchMeta.missing.push({ kind: uniqueRel, reason: '仅取图文档内未包含可提取图片，已跳过正文' });
        } else {
          for (const [mName, b64] of mediaEntries) {
            const mBuf = Buffer.from(b64, 'base64');
            const savedImg = writeBatchBytes(projectRoot, materialDirAbs, `aux-images/${uniqueRel}/${path.posix.basename(mName)}`, mBuf);
            if (!savedImg) return { error: makeWaiting('source_acquisition_error', `仅取图提取落盘冲突：${relKey}#${mName}`) };
            extraImages.push({ origin: `${uniqueRel}#${mName}`, path: savedImg.path, sha256: savedImg.sha256, bytes: savedImg.bytes, kind: itemKind });
          }
        }
      } else {
        batchMeta.missing.push({ kind: uniqueRel, reason: '仅取图来源不含可提取图片，已跳过正文' });
      }
      continue;
    }

    if (isSystem) {
      files.push({
        origin: relKey,
        bytes: rawBytes,
        id: ent.id || (recIt?.role && recIt?.ticket ? `system:${recIt.role}:${recIt.ticket}` : `system:${relKey}`),
        kind: 'system',
        role: ent.role ?? recIt?.role ?? null,
        ticket: ent.ticket ?? recIt?.ticket ?? null,
        title: ent.title ?? recIt?.title ?? null,
        revision: ent.revision ?? recIt?.revision ?? null,
        authority: ent.authority ?? recIt?.authority ?? null,
        source_kind: ent.source_kind ?? recIt?.source_kind ?? recIt?.role ?? 'system',
        reused: true,
      });
    } else if (isDirect) {
      files.push({
        origin: `direct/${relKey}`,
        bytes: rawBytes,
        id: ent.id || `direct:${relKey}`,
        kind: 'direct',
        source_kind: 'local_document',
      });
    } else {
      files.push({
        origin: `local-supplements/${relKey}`,
        bytes: rawBytes,
        id: ent.id || `local:${relKey}`,
        kind: 'local',
        source_kind: 'local_document',
      });
    }
  }

  if (source.sourceKind === 'system_ticket' && sel.receipt) {
    if (sawAnySystemSelected) {
      batchMeta.remote_baseline = sel.receipt.remote_baseline ?? null;
      batchMeta.remote_attachments = sel.receipt.remote_attachments ?? null;
      batchMeta.baseline_gap = sel.receipt.baseline_gap ?? null;
      batchMeta.fetched_at = sel.receipt.fetched_at ?? null;
      batchMeta.parent_no = sel.receipt.parentNo ?? null;
      batchMeta.rr_no = sel.receipt.rrNo ?? null;
      if (Array.isArray(sel.receipt.missing) && sel.receipt.missing.length) {
        batchMeta.missing.push(...sel.receipt.missing);
      }
    }
    for (const rv of sel.receipt.reviews ?? []) {
      const rvRel = rv?.path ?? rv?.saved;
      if (!rvRel || !rv?.sha256) continue;
      const reviewKey = normalizeReviewRelKey(rv, rvRel, source.featureRoot, projectRoot);
      if (!reviewKey) {
        batchMeta.missing.push({ kind: `review:${rvRel}`, reason: `回稿相对路径非法：${rvRel}` });
        continue;
      }
      try {
        const rvAbs = resolveAuthorizedPath(projectRoot, [source.featureRoot], rvRel);
        if (!fs.existsSync(rvAbs) || !fs.statSync(rvAbs).isFile()) {
          batchMeta.missing.push({ kind: `review:${reviewKey}`, reason: `回稿原件缺失：${rvRel}` });
          continue;
        }
        const copied = copyBatchFile(projectRoot, materialDirAbs, `reviews/${reviewKey}`, rvAbs, rv.sha256);
        if (!copied) {
          batchMeta.missing.push({ kind: `review:${reviewKey}`, reason: `回稿摘要不符或目标路径存在异字节冲突：${reviewKey}` });
          continue;
        }
        batchMeta.reviews.push({ origin: reviewKey, path: copied.path, sha256: copied.sha256 });
      } catch (err) {
        batchMeta.missing.push({ kind: `review:${reviewKey}`, reason: `回稿读取受阻：${err?.message ?? err}` });
      }
    }
  }

  if (!files.length && !extraImages.length && !pubOnlyPaths.length) {
    return {
      error: makeWaiting(
        excluded.size > 0 ? 'source_all_excluded' : 'source_empty',
        excluded.size > 0
          ? '本轮所有候选材料均已明确排除，未扩大范围，请补充适用材料或调整本轮选择后继续。'
          : (batchMeta.missing.length
            ? `本轮无可用工程正文（${batchMeta.missing.map(m => `${m.kind}: ${m.reason}`).join('；')}），未退回整目录扫描。`
            : '本轮确认集合为空，未扩大范围，请先确认适用材料再继续。'),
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

    const reqIdentity = readRequestIdentity(projectRoot, ctx?.request_ref);
    const resolved = resolveAcquireSource(ctx, projectRoot, reqIdentity);
    if (resolved.error) return resolved.error;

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
