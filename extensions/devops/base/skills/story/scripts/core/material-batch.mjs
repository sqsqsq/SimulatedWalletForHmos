/**
 * 系统与本地批次取件、可读稿生成与批次回执读写（零宿主接入层依赖）。
 */
import * as fs from 'node:fs';
import * as path from 'node:path';
import { spawnSync } from 'node:child_process';
import { imageLinks } from './story-check.mjs';
import {
  atomicWriteJson, canonicalJson, computeRemoteBaselineSha256, extensionRoot, isSystemRequirement,
  normalizeRemoteAttachments, plainFeatureRoot, relDisplay, resolveAuthorizedPath, sha256Hex,
} from '../../../../hooks/shared/paths.mjs';
import {
  IMG_EXTS, MD_EXTS, MaterialError, SYS_ROLES, derivedName, fileDigest, isLocalRef, isTextUtf8,
  nowIso, posix, relinkMd, runDocxSvg, scanInbox, storedName,
} from './material-inventory.mjs';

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
  for (const row of receipt.items) {
    const { role, name, status, saved, sha256 } = row;
    if (!name || path.basename(name) !== name || name === '..') throw new MaterialError('请渠道提供批次内的原件名');
    if (status === 'absent' || status === 'failed') {
      if (role || status === 'failed') missing.push({ kind: role || name, reason: safeRemoteReason(row, status), status });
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
      missing.push({ kind: role || name, status: 'failed', reason: name + ' 与本次渠道摘要不一致，须重新取得原件' });
      continue;
    }
    const stored = status === 'same' ? saveBatchFile(projectRoot, destAbs, 'originals/' + name, bytes)
      : { path: relDisplay(projectRoot, file), sha256, bytes: bytes.length };
    if (row.review) {
      reviews.push({ origin: name, ...stored, ticket: row.ticket, status, delivery_return: Boolean(row.delivery_return) });
      continue;
    }
    if (!SYS_ROLES.has(role) || row.ticket !== ({ AR: ticket, SR: receipt.parentNo, RR: receipt.rrNo })[role]) {
      throw new MaterialError('正文与本次需求系统关联单不符：' + name);
    }
    const revision = typeof row.revision === 'string' ? row.revision.trim() || null : null;
    files.push({ origin: name, bytes, stored, id: 'system:' + role + ':' + row.ticket, kind: 'system', role, ticket: row.ticket,
      title: row.title, revision, authority: row.authority, source_kind: row.source_kind || role, reused: status === 'same', fetch_status: status });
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
  if (options?.saveBatchReceipt && result.ok) {
    const receiptAbs = resolveAuthorizedPath(projectRoot, [destAbs], path.join(destAbs, '.batch-receipt.json'));
    const batchReceipt = {
      schema: 1,
      mode: 'system',
      reqNo: ticket,
      parentNo: receipt.parentNo ?? null,
      rrNo: receipt.rrNo ?? null,
      fetchedAt: receipt.fetchedAt ?? acquiredAt,
      acquired_at: acquiredAt,
      remote_baseline: result.remote_baseline ?? null,
      remote_attachments: result.remote_attachments ?? null,
      baseline_gap: result.baseline_gap ?? null,
      items: (result.items ?? []).map(it => ({
        origin: it.origin,
        role: it.role ?? null,
        ticket: it.ticket ?? null,
        title: it.title ?? null,
        revision: it.revision ?? null,
        authority: it.authority ?? null,
        source_kind: it.source_kind ?? null,
        original_path: it.original_path,
        original_sha256: it.original_sha256,
        readable_path: it.readable_path,
        readable_sha256: it.readable_sha256,
      })),
      reviews: (result.reviews ?? []).map(rv => ({
        origin: rv.origin,
        path: rv.path,
        sha256: rv.sha256,
        ticket: rv.ticket ?? null,
        review: true,
      })),
    };
    atomicWriteJson(receiptAbs, batchReceipt, { root: projectRoot, allowedRoots: [destAbs] });
    result.batch_receipt_path = relDisplay(projectRoot, receiptAbs);
  }
  return result;
}
