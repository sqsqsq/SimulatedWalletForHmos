/**
 * 系统与本地批次取件、可读稿生成与批次回执读写（零宿主接入层依赖）。
 */
import * as fs from 'node:fs';
import * as path from 'node:path';
import { spawnSync } from 'node:child_process';
import { imageLinks } from '../../../../hooks/shared/markdown-links.mjs';
import {
  atomicWriteJson, canonicalJson, computeRemoteBaselineSha256, extensionRoot, isSystemRequirement,
  normalizeRemoteAttachments, plainFeatureRoot, relDisplay, resolveAuthorizedPath, sha256Hex,
} from '../../../../hooks/shared/paths.mjs';
import {
  IMG_EXTS, MD_EXTS, MaterialError, SYS_ROLES, cmpStr, derivedName, fileDigest, isLocalRef, isTextUtf8,
  nowIso, posix, relinkMd, runDocxSvg, scanInbox, storedName,
} from './material-inventory.mjs';

/** 从原生 session_ref 解析最后一个 `#` 后的消息 ID；无效返回 null。 */
export function parseSessionUserId(sessionRef) {
  const raw = String(sessionRef ?? '').trim();
  const hashIdx = raw.lastIndexOf('#');
  if (hashIdx <= 0 || hashIdx >= raw.length - 1) return null;
  const uid = raw.slice(hashIdx + 1).trim();
  return uid || null;
}

function saveBatchFile(root, dir, name, bytes) {
  const ref = suffix => resolveAuthorizedPath(root, [dir], path.join(dir, suffix));
  let target = ref(name);
  // 可读件的目录已固定版本。遇到人工改动时保留现场，不能在同层再放另一张同名异版图。
  if (name.startsWith('originals/') && fs.existsSync(target) && !fs.readFileSync(target).equals(bytes)) {
    target = ref(path.join(path.dirname(name), storedName(name, bytes)));
  }
  const rel = relDisplay(root, target);
  if (fs.existsSync(target)) {
    if (!fs.readFileSync(target).equals(bytes)) throw new MaterialError(rel + ' 已被修改，请选新批次，保留旧件');
  } else {
    fs.mkdirSync(path.dirname(target), { recursive: true });
    fs.writeFileSync(target, bytes, { flag: 'wx' });
  }
  return { path: rel, sha256: sha256Hex(bytes), bytes: bytes.length };
}

// 原件先落到真实版本路径，再据该路径生成可读稿。相邻图片同名换版也会改变引用它的稿件。
export function readBatch(root, dir, files, batch) {
  const { images, originals, items, missing } = batch;
  const save = (rel, buf) => saveBatchFile(root, dir, rel, buf);
  const refs = new Map();
  for (const file of files) {
    const { origin, bytes } = file;
    const stored = file.stored ?? save('originals/' + origin, bytes);
    const original = { ...stored, origin, kind: file.kind ?? batch.mode, id: file.id };
    refs.set(origin, { original, bytes });
    originals.push(original);
  }
  for (const { bytes, stored, ...source } of files) {
    const { origin } = source;
    const ext = path.extname(origin).toLowerCase();
    if (IMG_EXTS.has(ext)) continue;
    const { original } = refs.get(origin);
    const item = { ...source, kind: source.kind ?? batch.mode, original_path: original.path, original_sha256: original.sha256,
      original_bytes: original.bytes, readable_path: null, readable_sha256: null, readable_bytes: 0, assets: [] };
    items.push(item);
    try {
      let readable = original;
      const docx = ext === '.docx';
      if (docx || MD_EXTS.has(ext)) {
        const from = path.posix.dirname(origin);
        const keyOf = target => docx ? target : path.posix.join(from, target);
        // 读取者只会扫描登记正文的同层。先按原文找出真正引用的图，再确定这版的目录。
        const media = new Map();
        let text;
        if (docx) {
          const result = runDocxSvg(['--convert', path.resolve(root, original.path), '--asset-ref', '@media']);
          text = result.text;
          for (const [name, encoded] of Object.entries(result.media_base64)) {
            media.set('@media/' + name, { name, bytes: Buffer.from(encoded, 'base64'),
              origin: origin + '#' + name, id: item.id + '#' + name });
          }
        } else {
          text = new TextDecoder('utf8', { fatal: true, ignoreBOM: true }).decode(bytes);
          for (const line of text.split(/\r?\n/)) {
            for (const link of imageLinks(line).images) {
              if (!isLocalRef(link.path)) continue;
              const key = keyOf(link.path);
              const ref = refs.get(key);
              const suffix = path.posix.extname(key);
              if (!ref || !IMG_EXTS.has(suffix.toLowerCase())) continue;
              media.set(key, { name: derivedName(key) + suffix, bytes: ref.bytes, origin: key,
                id: ref.original.id, original_path: ref.original.path, sha256: ref.original.sha256 });
            }
          }
        }
        const version = docx || !media.size ? original.sha256 :
          sha256Hex(canonicalJson([original.sha256, ...Array.from(media, ([key, img]) => [key, img.sha256])]));
        const folder = 'readable/' + origin + '.' + version.slice(0, 16);
        const to = path.resolve(dir, folder);
        const assets = new Map();
        for (const { bytes: body, ...meta } of media.values()) {
          const asset = { ...meta, ...save(folder + '/' + meta.name, body), kind: item.kind };
          assets.set(asset.path, asset);
        }
        const linked = relinkMd(text, target => {
          const key = keyOf(target);
          if (media.has(key)) return media.get(key).name;
          const ref = !docx && refs.get(key);
          return ref ? posix(path.relative(to, path.resolve(root, ref.original.path))) : null;
        });
        if (!linked.trim() || linked.includes('\0')) throw new MaterialError('没有可读正文');
        readable = save(folder + '/document.md', Buffer.from(linked));
        const delivered = fs.readFileSync(path.resolve(root, readable.path), 'utf8');
        // 复用目录时也要核宿主实际会看到的同层图，人工添加的文件留在原处。
        const extra = fs.readdirSync(to).filter(name => IMG_EXTS.has(path.extname(name).toLowerCase())
          && !assets.has(relDisplay(root, path.join(to, name))));
        if (extra.length) throw new MaterialError('本版目录含其他图片，请保留现场并更换批次：' + extra.join('、'));
        const gaps = [];
        for (const line of delivered.split(/\r?\n/)) {
          const links = imageLinks(line);
          gaps.push(...links.bad.map(b => b.text));
          for (const link of links.images) {
            if (link.external) continue;
            const file = link.path && path.resolve(to, link.path);
            const img = file && assets.get(relDisplay(root, file));
            if (!img || !img.bytes || fileDigest(file) !== img.sha256) gaps.push(link.target);
            else if (!item.assets.includes(img)) item.assets.push(img);
          }
        }
        images.push(...assets.values());
        if (gaps.length) item.error = '图片缺失或不可读：' + gaps.join('、');
      } else if (!isTextUtf8(bytes) || bytes.includes(0) || !bytes.toString('utf8').trim()) {
        throw new MaterialError('正文为空或不是可读 UTF-8 文件');
      }
      Object.assign(item, { readable_path: readable.path, readable_sha256: readable.sha256,
        readable_bytes: readable.bytes, status: item.error ? 'partial' : 'ok' });
    } catch (err) {
      item.status = 'unreadable';
      item.error = err.message;
    }
    if (item.error) missing.push({ kind: origin, status: item.status, reason: item.error });
  }
  // 独立交回未被正文引用的原图，保留为库存，不放到任何可读稿旁。
  const linked = new Set(images.map(img => img.origin));
  for (const ref of originals) {
    if (IMG_EXTS.has(path.extname(ref.origin).toLowerCase()) && !linked.has(ref.origin)) images.push(ref);
  }
  // 本地登记正文时宿主只自动附带这四种同层图。保留其他格式的原图，交读者逐件核可见性。
  if (batch.mode === 'local') {
    for (const item of items) {
      for (const asset of item.assets) {
        if (!/\.(?:png|jpe?g|webp)$/i.test(asset.path)) {
          missing.push({ kind: 'visual_input', path: asset.path, document: item.readable_path,
            reason: asset.path + ' 未由正文同层扫描送达。请核对本次已获准的可视原件，未核前只保留依赖该图的判断。' });
        }
      }
    }
  }
  const read = items.some(item => item.readable_path);
  const obtained = read || (!items.length && images.some(img => img.bytes));
  const status = obtained ? (missing.length ? 'partial' : 'complete') : 'unavailable';
  const reason = missing.some(row => row.status === 'failed') ? 'source_fetch_failed'
    : items.length ? 'source_unreadable' : 'source_empty';
  return { ...batch, status, ok: obtained, ...(!obtained && {
    reason, unlock_condition: missing.map(m => m.kind + ' ' + m.reason).join('、') || '请提供可读的原件。',
  }) };
}

export function acquire(source, destination, options = null) {
  const projectRoot = path.resolve(source?.projectRoot || '.');
  const rawDest = typeof destination === 'string' ? destination : destination?.dir;
  const allowedRoots = options?.allowedRoots ?? (typeof destination === 'object' ? destination?.allowedRoots : null) ?? [projectRoot];
  const destAbs = resolveAuthorizedPath(projectRoot, allowedRoots, rawDest);
  if (destAbs === projectRoot) throw new MaterialError('请指定工程内独立批次目录');
  const locator = String(source?.locator ?? source?.feature ?? '').trim();
  const feature = source?.feature === null ? null : String(source?.feature ?? locator).trim() || null;
  const requestedKind = String(source?.kind ?? 'auto').trim().toLowerCase();
  const explicitSourceDir = source?.sourceDir ? path.resolve(projectRoot, String(source.sourceDir)) : null;
  const isLocal = requestedKind === 'local'
    || Boolean(explicitSourceDir)
    || (requestedKind !== 'system' && !isSystemRequirement(locator));

  const acquiredAt = nowIso();
  fs.mkdirSync(destAbs, { recursive: true });
  const batch = { mode: isLocal ? 'local' : 'system', feature, resumable_feature: feature, locator, acquired_at: acquiredAt,
    destination: relDisplay(projectRoot, destAbs), items: [], images: [], originals: [], reviews: [],
    missing: [], remote_baseline: null };
  const files = [];
  if (isLocal) {
    const isExplicitLocalDir = Boolean(explicitSourceDir || locator.startsWith('local:'));
    const featureRoot = source?.featureRoot ? path.resolve(projectRoot, String(source.featureRoot)) : null;
    const src = explicitSourceDir ?? (locator.startsWith('local:') ? path.resolve(projectRoot, locator.slice(6))
      : path.join(featureRoot ?? plainFeatureRoot(projectRoot, feature), 'inbox'));
    const stat = fs.lstatSync(src, { throwIfNoEntry: false });
    if (stat?.isSymbolicLink()) throw new MaterialError('本地来源不允许符号链接：' + relDisplay(projectRoot, src));
    const paths = stat?.isFile() ? [src] : scanInbox(src, { destination: destAbs, filesOnly: true, excludeReviewDir: !isExplicitLocalDir }).sources;
    if (!paths.length) batch.missing.push({ kind: 'local_source',
      reason: (stat ? '没有材料：' : '来源不存在：') + relDisplay(projectRoot, src) });
    for (const file of paths) {
      const origin = stat?.isFile() ? path.basename(file) : posix(path.relative(src, file));
      try {
        files.push({ origin, id: 'local:' + origin, bytes: fs.readFileSync(file), kind: 'local' });
      } catch (error) {
        batch.missing.push({ kind: origin, status: 'failed', reason: error.message });
      }
    }
    return readBatch(projectRoot, destAbs, files, batch);
  }

  // External system acquisition (strictly for explicit AR* / system requests)
  if (source?.allowNetwork === false) {
    return {
      ok: false, status: 'waiting', reason: 'network_disabled',
      unlock_condition: '当前取材调用禁止联网，无法访问外部需求系统；请提供本地材料或允许外部取材后重试。',
    };
  }
  const ticket = locator.replace(/^system:/i, '').trim();
  if (!isSystemRequirement(ticket)) {
    return {
      ok: false, status: 'waiting', reason: 'invalid_system_locator',
      unlock_condition: `外部需求系统单号必须以 AR 开头，当前收到 ${ticket || '（空）'}。`,
    };
  }
  const ext = extensionRoot(projectRoot);
  const storyJs = path.join(ext, 'devops', 'adapters', 'scripts', 'story.js');
  if (!fs.existsSync(storyJs)) {
    return {
      ok: false, status: 'waiting', reason: 'adapter_missing',
      unlock_condition: `目标仓缺少需求系统对接脚本 ${relDisplay(projectRoot, storyJs)}，请配置对接层后继续。`,
    };
  }
  const adapterDirRel = relDisplay(projectRoot, path.dirname(storyJs));
  // 凭据由目标渠道在获权进程内部自行解析，通用层不探测个人配置也不向命令传递密钥
  const remoteOut = fs.mkdtempSync(path.join(destAbs, 'remote-'));
  const run = spawnSync(process.execPath,
    [storyJs, 'fetch', ticket, '--project-root', projectRoot, '--batch-dir', remoteOut],
    { cwd: projectRoot, encoding: 'utf8', maxBuffer: 32 * 1024 * 1024, timeout: 120_000 });
  let receipt = null;
  try { receipt = JSON.parse(run.stdout); } catch { /* 解析失败不臆断缺凭据，也不回显原始 stderr 或绝对路径 */ }
  if (receipt?.reason === 'token_missing') {
    return {
      ok: false, status: 'waiting', reason: 'token_missing',
      unlock_condition: `需求系统 fetch 缺少访问凭据，请在 ${adapterDirRel} 完成环境授权配置后重试。`,
    };
  }
  if (['permission_denied', 'forbidden', 'unauthorized'].includes(receipt?.reason)) {
    return {
      ok: false, status: 'waiting', reason: 'permission_denied',
      unlock_condition: `当前凭据无权执行需求系统 fetch 操作，请核对目标单权限或 ${adapterDirRel} 的授权范围后重试。`,
    };
  }
  if (receipt?.reason === 'version_conflict' && receipt.remote_version
      && typeof receipt.remote_version.revision === 'string'
      && /^[a-f0-9]{64}$/.test(String(receipt.remote_version.sha256 ?? ''))) {
    return {
      ok: false, status: 'waiting', reason: 'version_conflict',
      remote_version: { revision: receipt.remote_version.revision, sha256: receipt.remote_version.sha256 },
      unlock_condition: '本单远端版本冲突，请核对渠道当前版本后继续。',
    };
  }
  if (receipt?.mode !== 'fetch' || receipt.reqNo !== ticket || !Array.isArray(receipt.items)
      || receipt.out !== remoteOut || (run.status !== 0 && !receipt.failed)) {
    return {
      ok: false, status: 'waiting', reason: 'source_fetch_failed',
      unlock_condition: `需求系统 fetch 未返回完整批次回件，请核对 ${adapterDirRel} 对 fetch --batch-dir 的实现、单号与对接状态后重试。`,
    };
  }
  const { reviews, missing } = batch;
  const ticketRoot = source?.featureRoot
    ? resolveAuthorizedPath(projectRoot, [projectRoot], source.featureRoot)
    : plainFeatureRoot(projectRoot, ticket);
  const safeRemoteReason = (row, fallback) => {
    const raw = String(row?.note ?? fallback ?? '').trim();
    if (!raw || /[A-Za-z]:\\|\/Users\/|\/home\/|Bearer\s|token|secret|password|authorization/i.test(raw)) return fallback;
    return raw.length <= 160 ? raw : `${raw.slice(0, 157)}...`;
  };
  const receiptStatusRows = [];
  for (const row of receipt.items) {
    const { role, name, status, saved, sha256 } = row;
    if (!name || path.basename(name) !== name || name === '..') throw new MaterialError('请渠道提供批次内的原件名');
    if (status === 'absent' || status === 'failed') {
      const reason = safeRemoteReason(row, status);
      if (role || status === 'failed') missing.push({ kind: role || name, reason, status });
      receiptStatusRows.push({
        role: role ?? null,
        name,
        origin: name,
        status,
        saved: null,
        sha256: null,
        ticket: row.ticket ?? null,
        note: reason,
        review: Boolean(row.review),
        ...(row.delivery_return !== undefined ? { delivery_return: Boolean(row.delivery_return) } : {}),
      });
      continue;
    }
    if (!['fetched', 'same'].includes(status) || !saved || !row.ticket || !/^[a-f0-9]{64}$/.test(sha256)) {
      throw new MaterialError('取材回件缺少可核的状态、单号、文件或摘要');
    }
    const base = status === 'same' ? ticketRoot : remoteOut;
    const file = resolveAuthorizedPath(projectRoot, [base], path.resolve(base, saved));
    resolveAuthorizedPath(projectRoot, [projectRoot], file);
    const bytes = fs.statSync(file, { throwIfNoEntry: false })?.isFile() ? fs.readFileSync(file) : null;
    if (!bytes || sha256Hex(bytes) !== sha256) {
      const reason = name + ' 与本次渠道摘要不一致，须重新取得原件';
      missing.push({ kind: role || name, status: 'failed', reason });
      receiptStatusRows.push({
        role: role ?? null, name, origin: name, status: 'failed', saved: null, sha256: null,
        ticket: row.ticket ?? null, note: reason, review: Boolean(row.review),
      });
      continue;
    }
    const stored = status === 'same' ? saveBatchFile(projectRoot, destAbs, 'originals/' + name, bytes)
      : { path: relDisplay(projectRoot, file), sha256, bytes: bytes.length };
    if (row.review) {
      const revEntry = {
        origin: name,
        name,
        ...stored,
        saved: stored.path,
        ticket: row.ticket,
        status,
        review: true,
        ...(row.delivery_return !== undefined ? { delivery_return: Boolean(row.delivery_return) } : {}),
      };
      reviews.push(revEntry);
      continue;
    }
    if (!SYS_ROLES.has(role) || row.ticket !== ({ AR: ticket, SR: receipt.parentNo, RR: receipt.rrNo })[role]) {
      throw new MaterialError('正文与本次需求系统关联单不符：' + name);
    }
    const revision = typeof row.revision === 'string' ? row.revision.trim() || null : null;
    files.push({
      origin: name, bytes, stored, id: 'system:' + role + ':' + row.ticket, kind: 'system', role, ticket: row.ticket,
      title: row.title, revision, authority: row.authority, source_kind: row.source_kind || role,
      reused: status === 'same', fetch_status: status, saved: stored.path,
    });
    if (role === 'AR' && revision && bytes.length) {
      if (receipt.remote_attachments_complete === true) {
        const normalizedAtts = normalizeRemoteAttachments(receipt.remote_attachments);
        const compositeSha = normalizedAtts ? computeRemoteBaselineSha256(sha256, normalizedAtts) : null;
        if (compositeSha) {
          batch.remote_baseline = { revision, sha256: compositeSha };
          batch.remote_attachments = normalizedAtts;
        } else {
          batch.baseline_gap = '远端受管附件清单格式异常，不具备覆盖基线';
        }
      } else {
        batch.baseline_gap = '本次仅取得正文但未确认远端受管附件范围，不具备覆盖基线';
      }
    }
  }
  if (!batch.remote_baseline && !batch.baseline_gap) batch.baseline_gap = '本次未取得可核的本单远端正文和版本，不具备覆盖依据';
  const result = readBatch(projectRoot, destAbs, files, { ...batch, fetched_at: receipt.fetchedAt,
    parent_no: receipt.parentNo, rr_no: receipt.rrNo });

  const sessionRef = typeof options?.sessionRef === 'string' && options.sessionRef.trim() ? options.sessionRef.trim() : null;
  const userId = sessionRef ? parseSessionUserId(sessionRef) : null;
  if (sessionRef) {
    result.session_ref = sessionRef;
    if (userId) result.user_id = userId;
  }

  if (options?.saveBatchReceipt) {
    const receiptAbs = resolveAuthorizedPath(projectRoot, [destAbs], path.join(destAbs, '.batch-receipt.json'));
    const hasFailed = missing.some(row => row.status === 'failed');
    const reviewOutRel = typeof receipt.review_out === 'string' && receipt.review_out.trim()
      ? (() => {
        try { return relDisplay(projectRoot, resolveAuthorizedPath(projectRoot, [projectRoot], receipt.review_out)); } catch { return null; }
      })()
      : null;
    const savedItems = [
      ...(result.items ?? []).map(it => ({
        origin: it.origin,
        name: it.origin,
        role: it.role ?? null,
        status: it.fetch_status ?? (it.reused ? 'same' : 'fetched'),
        saved: it.original_path,
        sha256: it.original_sha256,
        ticket: it.ticket ?? null,
        title: it.title ?? null,
        revision: it.revision ?? null,
        authority: it.authority ?? null,
        source_kind: it.source_kind ?? null,
        original_path: it.original_path,
        original_sha256: it.original_sha256,
        readable_path: it.readable_path,
        readable_sha256: it.readable_sha256,
        ...(Array.isArray(it.assets) && it.assets.length
          ? {
            assets: it.assets.map(a => ({
              origin: a.origin ?? null,
              path: a.path,
              sha256: a.sha256,
              bytes: a.bytes ?? null,
            })),
          }
          : {}),
      })),
      ...receiptStatusRows.filter(r => !r.review),
    ];
    const batchReceipt = {
      schema: 1,
      mode: 'system',
      ok: result.ok && !hasFailed,
      status: hasFailed ? 'partial_failed' : result.status,
      reqNo: ticket,
      parentNo: receipt.parentNo ?? null,
      rrNo: receipt.rrNo ?? null,
      fetchedAt: receipt.fetchedAt ?? acquiredAt,
      acquired_at: acquiredAt,
      batch_dir: relDisplay(projectRoot, destAbs),
      ...(sessionRef ? { session_ref: sessionRef } : {}),
      ...(userId ? { user_id: userId } : {}),
      remote_baseline: hasFailed ? null : (result.remote_baseline ?? null),
      remote_attachments: hasFailed ? null : (result.remote_attachments ?? null),
      baseline_gap: hasFailed ? '本次系统取件存在失败项，不刷新成功基线' : (result.baseline_gap ?? null),
      ...(reviewOutRel ? { review_out: reviewOutRel } : {}),
      ...(receipt.delivery_return !== undefined ? { delivery_return: receipt.delivery_return } : {}),
      items: savedItems,
      reviews: [
        ...(result.reviews ?? []).map(rv => ({
          origin: rv.origin,
          name: rv.origin,
          path: rv.path,
          saved: rv.path,
          sha256: rv.sha256,
          ticket: rv.ticket ?? null,
          status: rv.status ?? 'fetched',
          review: true,
          ...(rv.delivery_return !== undefined ? { delivery_return: Boolean(rv.delivery_return) } : {}),
        })),
        ...receiptStatusRows.filter(r => r.review),
      ],
      missing: result.missing ?? [],
    };
    atomicWriteJson(receiptAbs, batchReceipt, { root: projectRoot, allowedRoots: [destAbs] });
    result.batch_receipt_path = relDisplay(projectRoot, receiptAbs);
  }
  return result;
}

/** 读取并核验指定批次回执（严格只读、校验授权边界、批次目录、期望会话、单号与所有已取得原件字节摘要）。 */
export function readVerifiedBatchReceipt(projectRoot, featureDir, feature, receiptPath, options = null) {
  const { expectedSessionRef = null, allowHistorical = false } = options ?? {};
  const recRaw = String(receiptPath ?? '').trim();
  if (!recRaw) return { ok: false, error: '回执路径为空' };
  let recAbs;
  try {
    const fromProj = path.resolve(projectRoot, recRaw);
    recAbs = fs.existsSync(fromProj)
      ? resolveAuthorizedPath(projectRoot, [featureDir], fromProj)
      : resolveAuthorizedPath(featureDir, [featureDir], recRaw);
  } catch (err) {
    return { ok: false, error: `系统回执路径越界或不可读（${recRaw}）：${err.message}` };
  }
  if (!fs.existsSync(recAbs) || !fs.statSync(recAbs).isFile()) {
    return { ok: false, error: `系统回执不存在：${recRaw}` };
  }
  let recDoc;
  try {
    recDoc = JSON.parse(fs.readFileSync(recAbs, 'utf-8').replace(/^\uFEFF/, ''));
  } catch (err) {
    return { ok: false, error: `系统回执非合法 JSON（${recRaw}）：${err.message}` };
  }
  if (!recDoc || typeof recDoc !== 'object' || (recDoc.mode !== 'fetch' && recDoc.mode !== 'system')) {
    return { ok: false, error: `系统回执格式无效：${recRaw}` };
  }
  if (recDoc.reqNo && recDoc.reqNo !== feature) {
    return { ok: false, error: `系统回执单号（${recDoc.reqNo}）与当前单号（${feature}）不符` };
  }
  const recDir = path.dirname(recAbs);
  if (typeof recDoc.batch_dir === 'string' && recDoc.batch_dir.trim()) {
    let declaredBatchDir;
    try {
      declaredBatchDir = resolveAuthorizedPath(projectRoot, [featureDir], recDoc.batch_dir.trim());
    } catch (err) {
      return { ok: false, error: `系统回执批次目录越界（${recDoc.batch_dir}）：${err.message}` };
    }
    if (path.resolve(declaredBatchDir) !== path.resolve(recDir)) {
      return { ok: false, error: `系统回执声明的批次目录（${recDoc.batch_dir}）与回执实际所在目录不符` };
    }
  }
  const wantSession = typeof expectedSessionRef === 'string' && expectedSessionRef.trim() ? expectedSessionRef.trim() : null;
  const recSession = typeof recDoc.session_ref === 'string' && recDoc.session_ref.trim() ? recDoc.session_ref.trim() : null;
  if (wantSession && !allowHistorical) {
    if (!recSession) {
      return { ok: false, error: `系统回执缺少发起会话引用（独立 init 取件），不可冒充本轮系统取件（期望 ${wantSession}）` };
    }
    if (recSession !== wantSession) {
      return { ok: false, error: `系统回执属于会话 ${recSession}，与本轮期望会话 ${wantSession} 不一致` };
    }
  }
  const recItems = [];
  const absentOrFailed = [];
  const problems = [];
  for (const it of recDoc.items ?? []) {
    if (it?.review) continue;
    if (it?.status === 'absent' || it?.status === 'failed') {
      absentOrFailed.push({
        origin: it.origin ?? it.name ?? null,
        role: it.role ?? null,
        status: it.status,
        note: it.note ?? it.status,
      });
      continue;
    }
    const relOrig = typeof it?.original_path === 'string' ? it.original_path : (typeof it?.saved === 'string' ? it.saved : null);
    const wantSha = it?.original_sha256 ?? it?.sha256 ?? null;
    if (!relOrig || !/^[a-f0-9]{64}$/.test(String(wantSha ?? ''))) continue;
    let origAbs;
    try {
      const fromProj = path.resolve(projectRoot, relOrig);
      origAbs = fs.existsSync(fromProj)
        ? resolveAuthorizedPath(projectRoot, [featureDir], fromProj)
        : resolveAuthorizedPath(featureDir, [featureDir], path.resolve(recDir, relOrig));
    } catch (err) {
      problems.push(`系统回执原件路径越界（${relOrig}）：${err.message}`);
      continue;
    }
    const actualSha = fileDigest(origAbs);
    if (!actualSha || actualSha !== wantSha) {
      problems.push(`系统回执原件 ${relOrig} 缺失或字节已变化，不可复用`);
      continue;
    }
    const verifiedAssets = [];
    for (const a of Array.isArray(it.assets) ? it.assets : []) {
      if (!a?.path || !/^[a-f0-9]{64}$/.test(String(a.sha256 ?? ''))) continue;
      let aAbs;
      try {
        aAbs = resolveAuthorizedPath(projectRoot, [featureDir], a.path);
      } catch (err) {
        problems.push(`系统回执附带图片越界（${a.path}）：${err.message}`);
        continue;
      }
      const aSha = fileDigest(aAbs);
      if (!aSha || aSha !== a.sha256) {
        problems.push(`系统回执附带图片 ${a.path} 缺失或字节已变化，不可复用`);
        continue;
      }
      verifiedAssets.push({
        origin: a.origin ?? path.basename(aAbs),
        path: relDisplay(projectRoot, aAbs),
        sha256: aSha,
        bytes: fs.statSync(aAbs).size,
      });
    }
    recItems.push({
      origin: it.origin ?? it.name ?? path.basename(origAbs),
      role: it.role ?? null,
      status: it.status ?? 'fetched',
      ticket: it.ticket ?? null,
      title: it.title ?? null,
      revision: it.revision ?? null,
      authority: it.authority ?? null,
      source_kind: it.source_kind ?? it.role ?? null,
      original_path: relDisplay(projectRoot, origAbs),
      original_sha256: actualSha,
      readable_path: it.readable_path ?? null,
      readable_sha256: it.readable_sha256 ?? null,
      ...(verifiedAssets.length ? { assets: verifiedAssets } : {}),
    });
  }
  if (problems.length) return { ok: false, error: problems.join('；'), problems };
  return {
    ok: true,
    receipt: {
      path: relDisplay(featureDir, recAbs),
      project_path: relDisplay(projectRoot, recAbs),
      batch_dir: relDisplay(projectRoot, recDir),
      sha256: sha256Hex(fs.readFileSync(recAbs)),
      reqNo: recDoc.reqNo ?? feature,
      parentNo: recDoc.parentNo ?? null,
      rrNo: recDoc.rrNo ?? null,
      fetched_at: recDoc.fetchedAt ?? recDoc.fetched_at ?? null,
      acquired_at: recDoc.acquired_at ?? null,
      session_ref: recSession,
      user_id: recDoc.user_id ?? null,
      status: recDoc.status ?? (recDoc.ok === false ? 'partial_failed' : 'complete'),
      ok: recDoc.ok !== false,
      remote_baseline: recDoc.remote_baseline ?? null,
      remote_attachments: recDoc.remote_attachments ?? null,
      baseline_gap: recDoc.baseline_gap ?? null,
      review_out: recDoc.review_out ?? null,
      delivery_return: recDoc.delivery_return ?? null,
      items: recItems,
      absent_or_failed: absentOrFailed,
      reviews: Array.isArray(recDoc.reviews) ? recDoc.reviews : [],
      missing: Array.isArray(recDoc.missing) ? recDoc.missing : [],
    },
  };
}

/** 在本单 `materials/` 下只读查找与起始 `session_ref` 精确匹配的批次回执（无身份的独立 init 永不自动匹配）。 */
export function findMatchingBatchReceipts(projectRoot, featureDir, feature, sessionRef) {
  const want = String(sessionRef ?? '').trim();
  if (!want) return { matches: [], invalid: [] };
  const matDir = path.join(featureDir, 'materials');
  if (!fs.existsSync(matDir) || !fs.statSync(matDir).isDirectory()) return { matches: [], invalid: [] };
  const matches = [];
  const invalid = [];
  const entries = fs.readdirSync(matDir, { withFileTypes: true }).sort((a, b) => cmpStr(a.name, b.name));
  for (const ent of entries) {
    if (!ent.isDirectory() || ent.isSymbolicLink()) continue;
    const candAbs = path.join(matDir, ent.name, '.batch-receipt.json');
    if (!fs.existsSync(candAbs) || !fs.statSync(candAbs).isFile()) continue;
    let raw;
    try {
      raw = JSON.parse(fs.readFileSync(candAbs, 'utf-8').replace(/^\uFEFF/, ''));
    } catch (err) {
      invalid.push({ path: relDisplay(projectRoot, candAbs), reason: `JSON 无效：${err.message}` });
      continue;
    }
    if (String(raw?.session_ref ?? '').trim() !== want) continue;
    const checked = readVerifiedBatchReceipt(projectRoot, featureDir, feature, relDisplay(projectRoot, candAbs), { expectedSessionRef: want });
    if (checked.ok) matches.push(checked.receipt);
    else invalid.push({ path: relDisplay(projectRoot, candAbs), reason: checked.error });
  }
  return { matches, invalid };
}
