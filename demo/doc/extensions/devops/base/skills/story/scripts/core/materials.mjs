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
  CLASSES, DIRECT, DRAFT_CLS, GEN_MARK, IMG_EXTS, MD_EXTS, MaterialError, SYS_ROLES,
  cmpStr, computeMaterialBasisFromDoc, demote, derivedName, detectGeneratedArtifact, fileDigest, isLocalRef, isTextUtf8,
  keptPath, nowIso, posix, readMaterialManifest, readPath, relinkMd, reroot, runDocxSvg,
  safeLabel, scanDirectOriginals, scanInbox, storedName, validateSelectionDecision, writeOnce,
} from './material-inventory.mjs';
import {
  findMatchingBatchReceipts, parseSessionUserId, readVerifiedBatchReceipt,
} from './material-batch.mjs';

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

function writeCombinedDrafts(featureDir, manifest) {
  const groups = new Map(), inbox = path.join(featureDir, 'inbox');
  for (const it of manifest.items) {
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
  const written = [], held = [], heldDetails = [];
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
  return { written, held, heldDetails };
}

function missingMdImageProblems(key, full, keyMap, manifestItems) {
  const knownInbox = new Set(manifestItems.map(it => it.source?.inbox_path).filter(Boolean));
  const problems = [], text = fs.readFileSync(full, 'utf-8'), baseDir = path.posix.dirname(key);
  for (const line of text.split(/\r?\n/)) {
    for (const { target, image } of markdownLinks(line).links) {
      if (!image || !isLocalRef(target)) continue;
      const cut = target.search(/[?#]/);
      let raw;
      try { raw = decodeURIComponent(cut >= 0 ? target.slice(0, cut) : target); } catch { continue; }
      if (!raw) continue;
      const relKey = path.posix.normalize(path.posix.join(baseDir, raw));
      if (relKey.startsWith('..') || (!keyMap.has(relKey) && !knownInbox.has(relKey))) {
        problems.push(`「${key}」引用了收件箱不存在的本地图片：${raw}`);
      }
    }
  }
  return problems;
}

const VALID_USAGES = new Set(['engineering', 'publication_only', 'images_only', 'excluded']);

const SELECTION_FIELDS = ['items', 'overrides', 'usage_overrides', 'excluded', 'image_decisions', 'locator', 'user_id', 'confirmed_at'];

function resolveSelectionAssembly(
  projectRoot,
  feature,
  featureDir,
  { selectionData = null, sessionRef: cliSessionRef = null, receiptPath: cliReceiptPath = null, originText = null, expectedUserId = null },
  { keyMap, directMap, receipts, classify, manifest },
  problems,
) {
  if (selectionData !== null && (typeof selectionData !== 'object' || Array.isArray(selectionData))) {
    problems.push('--data 选择参数必须是 JSON 对象');
    return null;
  }
  const data = selectionData ?? {};
  const hasDecision = Object.hasOwn(data, 'decision');
  const hasSelectionFields = SELECTION_FIELDS.some(k => Object.hasOwn(data, k));
  if (!hasDecision && !hasSelectionFields) {
    if (cliReceiptPath) {
      const checked = readVerifiedBatchReceipt(projectRoot, featureDir, feature, String(cliReceiptPath).trim(), {
        expectedSessionRef: cliSessionRef ? String(cliSessionRef).trim() : null,
      });
      if (!checked.ok) problems.push(checked.error);
    }
    // 未传 decision 时普通整理绝不形成或刷新 notes.source_selection（裸 --session-ref 不代签）
    return null;
  }
  if (!hasDecision) {
    problems.push('确认本轮材料范围必须显式提供 --data.decision（{ basis: "origin"|"reply", choice, quote }）');
    return null;
  }
  const locator = typeof data.locator === 'string' && data.locator.trim() ? data.locator.trim() : feature;
  const decCheck = validateSelectionDecision(data.decision, { feature, locator, originText });
  if (!decCheck.ok) {
    problems.push(`--data.${decCheck.error}`);
    return null;
  }
  const decision = decCheck.decision;
  const sessionRef = String(cliSessionRef ?? data.session_ref ?? '').trim();
  const derivedUserId = parseSessionUserId(sessionRef);
  const explicitUserId = typeof data.user_id === 'string' && data.user_id.trim() ? data.user_id.trim() : '';
  const userId = derivedUserId || explicitUserId;
  if (!sessionRef || !userId) {
    problems.push('本轮来源确认缺少真实起始消息的 --session-ref（须含 #<消息ID>）');
  } else if (derivedUserId && explicitUserId && derivedUserId !== explicitUserId) {
    problems.push(`--data.user_id（${explicitUserId}）与起始引用解析的消息 ID（${derivedUserId}）不一致`);
  }
  if (expectedUserId && userId && expectedUserId !== userId) {
    problems.push(`确认用户标识（${userId}）与原请求起始用户（${expectedUserId}）不一致`);
  }
  if (!locator.startsWith('local:') && locator !== feature) {
    problems.push(`来源确认单号（${locator}）与当前单号（${feature}）不符`);
  }
  if (decision.choice === 'added' && keyMap.size === 0) {
    const hasNewDirect = [...directMap.entries()].some(([rel, d]) => {
      const cur = (manifest?.items ?? []).find(it => it.id === `direct:${rel}`);
      return !cur || cur.source?.sha256 !== d.sha;
    });
    if (!hasNewDirect) {
      const inboxRel = `${relDisplay(projectRoot, featureDir)}/inbox`;
      problems.push(`用户选择已放入新材料，但 ${inboxRel}/ 中未发现待导入文件；请核实文件已放入该目录或按实际意愿选择“现有材料就是全部”`);
    }
  }

  let verifiedReceipt = null;
  const explicitRec = String(cliReceiptPath ?? data.receipt ?? '').trim();
  if (explicitRec) {
    const checked = readVerifiedBatchReceipt(projectRoot, featureDir, feature, explicitRec, { expectedSessionRef: sessionRef || null });
    if (!checked.ok) problems.push(checked.error);
    else verifiedReceipt = checked.receipt;
  } else if (sessionRef) {
    const found = findMatchingBatchReceipts(projectRoot, featureDir, feature, sessionRef);
    if (found.matches.length === 1) {
      verifiedReceipt = found.matches[0];
    } else if (found.matches.length > 1) {
      problems.push(`起始引用匹配到多份本单系统回执（${found.matches.map(m => m.project_path).join('、')}），请显式传入 --receipt`);
    } else if (found.invalid.length) {
      problems.push(`匹配的系统回执不可用：${found.invalid.map(i => `${i.path}（${i.reason}）`).join('；')}`);
    }
  }

  const receiptKeyOf = (it) => (it?.role && it?.ticket ? `system:${it.role}:${it.ticket}` : `system:${it?.origin ?? ''}`);
  const matchReceiptItems = (spec) => (verifiedReceipt?.items ?? []).filter(it =>
    it.origin === spec || it.original_path === spec || `${it.role}:${it.ticket}` === spec || it.ticket === spec);

  const makeDirectHit = (d, label, wantSha) => (wantSha && wantSha !== d.sha
    ? { error: `「${label}」摘要与当前直放原稿不一致（原件已变更，请重新确认）` }
    : { kind: 'direct', id: `direct:${d.rel}`, key: d.rel, sha256: d.sha, from_receipt: false, receipt_item: null, direct_item: d });
  const makeLocalHit = (key, full, label, wantSha) => {
    const sha = sha256Hex(fs.readFileSync(full));
    return wantSha && wantSha !== sha
      ? { error: `「${label}」摘要与当前收件箱原件不一致（原件已变更，请重新确认）` }
      : { kind: 'local', id: `local:${key}`, key, sha256: sha, from_receipt: false, receipt_item: null, direct_item: null };
  };
  const makeSystemHit = (recMatch, label, wantSha) => (wantSha && wantSha !== recMatch.original_sha256
    ? { error: `「${label}」摘要与已核系统回执不一致` }
    : { kind: 'system', id: receiptKeyOf(recMatch), key: recMatch.origin, sha256: recMatch.original_sha256, from_receipt: true, receipt_item: recMatch, direct_item: null });

  const resolveEntrySource = (rawKey, wantSha = null) => {
    const raw = posix(String(rawKey ?? '').trim());
    if (!raw) return { error: '包含空路径' };
    if (raw.startsWith('direct:')) {
      const d = directMap.get(raw.slice('direct:'.length).replace(/^\.\//, ''));
      return d ? makeDirectHit(d, raw, wantSha) : { error: `引用的直放原稿不在当前单目录内：${raw}`, not_found: true };
    }
    if (raw.startsWith('local:')) {
      const localKey = raw.slice('local:'.length).replace(/^inbox\//, '');
      const full = keyMap.get(localKey);
      return full ? makeLocalHit(localKey, full, raw, wantSha) : { error: `引用的本地来源不在当前单收件箱内：${raw}`, not_found: true };
    }
    if (raw.startsWith('system:') || raw.startsWith('receipt:')) {
      const matches = matchReceiptItems(raw.replace(/^(?:system|receipt):/, ''));
      if (!matches.length) return { error: `引用的系统来源不在已核回执内：${raw}`, not_found: true };
      if (matches.length > 1) return { error: `系统来源「${raw}」匹配到多项（${matches.map(receiptKeyOf).join('、')}），请使用明确来源键` };
      return makeSystemHit(matches[0], raw, wantSha);
    }
    const bare = raw.replace(/^\.\//, ''), localKey = bare.replace(/^inbox\//, '');
    const directHit = !bare.startsWith('inbox/') ? (directMap.get(bare) ?? null) : null;
    const localFull = keyMap.get(localKey) ?? null;
    const recMatches = matchReceiptItems(localKey);
    const candidates = [
      ...(directHit ? [`direct:${directHit.rel}`] : []),
      ...(localFull ? [`local:${localKey}`] : []),
      ...recMatches.map(receiptKeyOf),
    ];
    if (candidates.length > 1) return { error: `存在同名来源冲突「${raw}」，请使用明确来源键 ${candidates.join(' 或 ')}` };
    if (directHit) return makeDirectHit(directHit, bare, wantSha);
    if (localFull) return makeLocalHit(localKey, localFull, localKey, wantSha);
    if (recMatches.length === 1) return makeSystemHit(recMatches[0], localKey, wantSha);
    return { error: `引用的来源不在当前单直放原稿、收件箱或已核系统回执内：${raw}`, not_found: true };
  };

  // 解析显式排除列表（按明确来源身份键区分 direct / local / system 同名件）
  const excludedMap = new Map();
  const explicitSpecs = [];
  const pushSpec = (resolved, usage) => {
    if (!resolved) return;
    explicitSpecs.push({
      kind: resolved.kind,
      path: resolved.key,
      id: resolved.id,
      role: resolved.receipt_item?.role ?? resolved.direct_item?.cls ?? null,
      ticket: resolved.receipt_item?.ticket ?? null,
      usage,
    });
  };
  const slotOf = (kind, key) => `${kind}:${key}`;
  const recordExcluded = (rawEntry, fallbackReason = '本轮明确排除') => {
    const rawKey = typeof rawEntry === 'string' ? rawEntry : rawEntry?.path;
    const trimmed = posix(String(rawKey ?? '').trim());
    if (!trimmed) return;
    const wantSha = typeof rawEntry === 'object' && rawEntry?.sha256 ? String(rawEntry.sha256) : null;
    const reason = (typeof rawEntry === 'object' && rawEntry?.reason) ? String(rawEntry.reason) : fallbackReason;
    const resolved = resolveEntrySource(trimmed, wantSha);
    if (resolved.error) {
      if (!resolved.not_found) {
        problems.push(`排除项 ${resolved.error}`);
        return;
      }
      const fallbackKind = trimmed.startsWith('direct:')
        ? 'direct'
        : ((trimmed.startsWith('system:') || trimmed.startsWith('receipt:')) ? 'system' : 'local');
      const fallbackKey = trimmed.replace(/^(?:direct:|local:|system:|receipt:)/, '').replace(/^inbox\//, '');
      excludedMap.set(slotOf(fallbackKind, fallbackKey), {
        kind: fallbackKind,
        id: `${fallbackKind}:${fallbackKey}`,
        path: fallbackKey,
        sha256: wantSha,
        reason,
      });
      explicitSpecs.push({ kind: fallbackKind, path: fallbackKey, id: `${fallbackKind}:${fallbackKey}`, role: null, ticket: null, usage: 'excluded' });
      return;
    }
    excludedMap.set(slotOf(resolved.kind, resolved.key), {
      kind: resolved.kind,
      id: resolved.id,
      path: resolved.key,
      sha256: resolved.sha256,
      reason,
      ...(resolved.from_receipt ? { from_receipt: true } : {}),
    });
    pushSpec(resolved, 'excluded');
  };
  for (const ex of Array.isArray(data.excluded) ? data.excluded : []) recordExcluded(ex);

  const normalizedSelected = [];

  if (Array.isArray(data.items)) {
    const explicitReceiptOrigins = new Set();
    for (const entry of data.items) {
      const rawKey = typeof entry === 'string' ? entry : entry?.path;
      const usageList = Array.isArray(entry?.usages)
        ? entry.usages.map(u => String(u ?? '').trim()).filter(Boolean)
        : [typeof entry === 'object' && entry?.usage ? String(entry.usage).trim() : 'engineering'];
      if (!usageList.length || usageList.some(u => !VALID_USAGES.has(u))) {
        problems.push(`--data.items[${rawKey}] 用途非法：${usageList.join(',')}`);
        continue;
      }
      const wantSha = typeof entry === 'object' && entry?.sha256 ? String(entry.sha256) : null;
      const resolved = resolveEntrySource(rawKey, wantSha);
      if (resolved.error) { problems.push(`--data.items ${resolved.error}`); continue; }
      if (resolved.from_receipt) explicitReceiptOrigins.add(resolved.key);
      for (const usage of usageList) {
        if (usage === 'excluded') {
          recordExcluded({ path: `${resolved.kind}:${resolved.key}`, sha256: resolved.sha256, reason: entry?.reason ?? '本轮明确排除' });
          continue;
        }
        pushSpec(resolved, usage);
        if (excludedMap.has(slotOf(resolved.kind, resolved.key))) continue;
        normalizedSelected.push({
          kind: resolved.kind,
          path: resolved.key,
          sha256: resolved.sha256,
          usage,
          reason: entry?.reason ?? null,
          from_receipt: resolved.from_receipt,
          receipt_item: resolved.receipt_item,
          direct_item: resolved.direct_item,
        });
      }
    }
    if (verifiedReceipt && data.items.length > 0) {
      for (const recIt of verifiedReceipt.items) {
        if (explicitReceiptOrigins.has(recIt.origin) || excludedMap.has(slotOf('system', recIt.origin))) continue;
        normalizedSelected.push({
          kind: 'system',
          path: recIt.origin,
          sha256: recIt.original_sha256,
          usage: 'engineering',
          reason: null,
          from_receipt: true,
          receipt_item: recIt,
          direct_item: null,
        });
      }
    }
  } else {
    const overrideMap = new Map();
    const recordOverride = (rawKey, usageList, wantSha, reason, label) => {
      if (!rawKey || !usageList.length || usageList.some(u => !VALID_USAGES.has(u))) {
        problems.push(`${label} 条目无效：${rawKey ?? ''}`);
        return;
      }
      const resolved = resolveEntrySource(rawKey, wantSha);
      if (resolved.error) { problems.push(`${label} ${resolved.error}`); return; }
      const mapKey = slotOf(resolved.kind, resolved.key);
      overrideMap.set(mapKey, { usages: usageList, reason });
      pushSpec(resolved, usageList.join(','));
      if (usageList.includes('excluded')) {
        recordExcluded({ path: `${resolved.kind}:${resolved.key}`, sha256: resolved.sha256, reason: reason ?? '本轮明确排除' });
      }
    };
    const rawOverrides = Array.isArray(data.overrides) ? data.overrides : [];
    for (const ov of rawOverrides) {
      const rawKey = typeof ov === 'string' ? ov : ov?.path;
      const usageList = Array.isArray(ov?.usages)
        ? ov.usages.map(u => String(u ?? '').trim()).filter(Boolean)
        : (typeof ov === 'object' && ov?.usage ? [String(ov.usage).trim()] : []);
      const wantSha = typeof ov === 'object' && ov?.sha256 ? String(ov.sha256) : null;
      recordOverride(rawKey, usageList, wantSha, ov?.reason ?? null, '--data.overrides');
    }
    if (data.usage_overrides && typeof data.usage_overrides === 'object' && !Array.isArray(data.usage_overrides)) {
      for (const [rawKey, usageRaw] of Object.entries(data.usage_overrides)) {
        const usageList = Array.isArray(usageRaw)
          ? usageRaw.map(u => String(u ?? '').trim()).filter(Boolean)
          : [String(usageRaw ?? '').trim()];
        recordOverride(rawKey, usageList, null, null, `--data.usage_overrides[${rawKey}]`);
      }
    }
    const pushDefaultSelected = (kind, key, sha, defaultUsage, extra) => {
      const slot = slotOf(kind, key);
      if (excludedMap.has(slot)) return;
      const ov = overrideMap.get(slot);
      for (const usage of ov?.usages ?? [defaultUsage]) {
        if (usage !== 'excluded') normalizedSelected.push({ kind, path: key, sha256: sha, usage, reason: ov?.reason ?? null, ...extra });
      }
    };
    for (const recIt of verifiedReceipt?.items ?? []) {
      pushDefaultSelected('system', recIt.origin, recIt.original_sha256, 'engineering', { from_receipt: true, receipt_item: recIt, direct_item: null });
    }
    for (const [dRel, dEntry] of [...directMap.entries()].sort((a, b) => cmpStr(a[0], b[0]))) {
      pushDefaultSelected('direct', dRel, dEntry.sha, 'engineering', { from_receipt: false, receipt_item: null, direct_item: dEntry });
    }
    for (const [key, full] of [...keyMap.entries()].sort((a, b) => cmpStr(a[0], b[0]))) {
      const cls = receipts[key]?.role ?? classify[key] ?? null;
      pushDefaultSelected('local', key, sha256Hex(fs.readFileSync(full)), cls === 'IMAGES' ? 'images_only' : 'engineering', { from_receipt: false, receipt_item: null, direct_item: null });
    }
  }

  let finalVerification = decCheck.verification;
  if (!problems.length && decision.choice === 'subset') {
    if (!explicitSpecs.length) {
      problems.push('--data.decision.choice=subset 必须提供明确的 items、overrides、usage_overrides 或 excluded');
    } else if (decision.basis === 'origin') {
      const subsetCheck = validateSelectionDecision(data.decision, {
        feature,
        locator,
        originText,
        selectedItems: normalizedSelected,
        explicitSpecs,
      });
      if (!subsetCheck.ok) {
        problems.push(`--data.${subsetCheck.error}`);
      } else {
        finalVerification = subsetCheck.verification;
      }
    }
  }

  return {
    locator,
    session_ref: sessionRef,
    user_id: userId,
    decision,
    verification: finalVerification,
    explicit_specs: explicitSpecs,
    confirmed_at: typeof data.confirmed_at === 'string' && data.confirmed_at.trim() ? data.confirmed_at.trim() : nowIso(),
    receipt: verifiedReceipt,
    selected_entries: normalizedSelected,
    excluded: [...excludedMap.values()],
    image_decisions: Array.isArray(data.image_decisions) ? data.image_decisions : [],
  };
}

export function importSources(projectRoot, feature, { featureDir: explicitDir = null, selectionData = null, sessionRef = null, receiptPath = null, originText = null, expectedUserId = null } = {}) {
  const featureDir = explicitDir ? path.resolve(explicitDir) : resolveFeatureRoot(projectRoot, feature);
  const manifest = readMaterialManifest(featureDir) ?? { schema: 1, feature, digest: null, items: [], drafts: {}, notes: {} };
  const inbox = path.join(featureDir, 'inbox'), { sources, receipts, classify } = scanInbox(inbox);
  const problems = [], unclassified = [], keyMap = new Map();
  for (const full of sources) {
    const key = posix(path.relative(inbox, full)), ext = path.extname(full).toLowerCase();
    keyMap.set(key, full);
    const rawBuf = fs.readFileSync(full);
    const actualSha = sha256Hex(rawBuf);
    const r = receipts[key];
    const cls = r?.role ?? (CLASSES.includes(classify[key]) ? classify[key] : null);
    if (ext !== '.docx' && !IMG_EXTS.has(ext) && !isTextUtf8(rawBuf)) {
      problems.push(`「${key}」不是可读 UTF-8 文本、.docx 或图片`);
    } else if (ext !== '.docx' && !IMG_EXTS.has(ext)) {
      const existing = manifest.items.find(it => (r ? it.id === `system:${r.role}:${r.ticket}` : it.source?.inbox_path === key));
      const gen = detectGeneratedArtifact(rawBuf, manifest, { ownSourceSha: existing?.source?.sha256 ?? null });
      if (gen) problems.push(`「${key}」${gen.reason}`);
    }
    if (r) {
      const expectedTicket = ({ AR: feature, SR: r.parentNo, RR: r.rrNo })[r.role];
      if (!r.reqNo || r.reqNo !== feature) {
        problems.push(`「${key}」的系统回执归属单号（${r.reqNo ?? '缺失'}）与当前单号 ${feature} 不符，保留两版并由责任人核实来源，不得转手工分类绕过`);
      } else if (!SYS_ROLES.has(r.role) || !r.ticket || !expectedTicket || r.ticket !== expectedTicket) {
        problems.push(`「${key}」的系统回执角色与关联单号不符（role=${r.role ?? '缺失'}，ticket=${r.ticket ?? '缺失'}，期望 ${expectedTicket ?? '缺失'}），保留原件与差异`);
      } else if (!r.saved || (posix(r.saved) !== `inbox/${key}` && posix(r.saved) !== key)) {
        problems.push(`「${key}」路径与系统回执记录（${r.saved ?? '缺失'}）不符，保留原件并核对来源回执`);
      } else if (!/^[a-f0-9]{64}$/.test(String(r.sha256 ?? '')) || r.sha256 !== actualSha) {
        problems.push(`「${key}」实际字节（${actualSha.slice(0, 12)}）与系统回执 .receipt.json（${String(r.sha256 ?? '缺失').slice(0, 12)}）不一致，保留两版并由责任人辨认，不按旧系统身份或手填分类直接采纳`);
      }
      continue;
    }
    if (!classify[key]) {
      problems.push(`「${key}」未在 inbox/.classify.json 归类（${CLASSES.join('/')}）`);
      unclassified.push({ key, preview_path: `${relDisplay(projectRoot, inbox)}/${key}` });
    }
    else if (!CLASSES.includes(classify[key])) problems.push(`「${key}」归类「${classify[key]}」非法`);
    else if (cls === 'MEETING' && ext !== '.docx') problems.push(`「${key}」为 MEETING 但只收 .docx`);
    else if (IMG_EXTS.has(ext) && cls !== 'UX') problems.push(`「${key}」为图片，只能归 UX`);
  }
  for (const k of Object.keys(classify)) if (!keyMap.has(k)) problems.push(`inbox/.classify.json 中的「${k}」不存在`);
  for (const [key, full] of keyMap) {
    const r = receipts[key], cls = r?.role ?? classify[key];
    const prev = manifest.items.find(it => (r
      ? it.id === `system:${r.role}:${r.ticket}`
      : (it.source?.inbox_path === key || it.id === `local:${key}` || it.id === `meeting:${key}`)));
    if (prev && prev.class !== cls) {
      const usage = prev.adopted?.draft ? `，关联草稿 ${prev.adopted.draft}` : '';
      problems.push(`「${key}」已作为 ${prev.class} 导入（${prev.id}@v${prev.version}${usage}），不可借同键或 --retire 直接改归为 ${cls}；如需建立独立新来源请另存为新路径并按新采用决定办理`);
    }
    if (cls !== 'MEETING' && MD_EXTS.has(path.extname(full).toLowerCase())) problems.push(...missingMdImageProblems(key, full, keyMap, manifest.items));
  }
  const directScan = scanDirectOriginals(featureDir, manifest, { collectErrors: true });
  for (const dErr of directScan.errors) problems.push(`「${dErr.path}」${dErr.reason}`);
  const directMap = new Map(directScan.entries.map(d => [d.rel, d]));
  const verifiedSelection = resolveSelectionAssembly(
    projectRoot, feature, featureDir,
    { selectionData, sessionRef, receiptPath, originText, expectedUserId },
    { keyMap, directMap, receipts, classify, manifest },
    problems,
  );
  if (problems.length) {
    throw new MaterialError(
      problems.join('\n'),
      unclassified.length ? { rule: 'import_classification_required', unclassified } : null,
    );
  }

  // 第一阶段（零写盘）：前置全部转换、仅图校验、会议完整性检查与写前冲突检查
  const stagedDocx = new Map();
  const sortedEntries = [...keyMap.entries()].sort((a, b) => cmpStr(a[0], b[0]));
  const prePlanned = new Map();
  const preDestCheck = new Map();
  const stageCheckWriteOnce = (rel, buf) => {
    const full = path.join(featureDir, ...rel.split('/'));
    if (preDestCheck.has(rel) && !preDestCheck.get(rel).equals(buf)) {
      problems.push(`${rel} 本批存在内容冲突，拒绝覆盖`);
      return;
    }
    if (fs.existsSync(full) && !fs.readFileSync(full).equals(buf)) {
      problems.push(`${rel} 已存在且内容不同：留存文件不覆盖`);
      return;
    }
    preDestCheck.set(rel, buf);
  };

  for (const [key, full] of sortedEntries) {
    const ext = path.extname(full).toLowerCase(), r = receipts[key], cls = r?.role ?? classify[key];
    const blob = fs.readFileSync(full), origSha = sha256Hex(blob);
    if (cls === 'MEETING') {
      const folderRel = `AR/story-src/meetings/${derivedName(key)}/${origSha.slice(0, 8)}`;
      let info;
      try {
        info = inspectMeetingDir(featureDir, folderRel, origSha);
      } catch (err) {
        problems.push(err.message);
        continue;
      }
      if (info.needConvert) {
        try {
          const conv = runDocxSvg(['--convert', full, '--asset-ref', 'media']);
          stagedDocx.set(key, conv);
          if (info.exists) verifyMeetingRebuild(folderRel, info, conv);
        } catch (err) {
          problems.push(`「${key}」文档转换失败：${err.message}`);
        }
      }
      continue;
    }
    const sid = r ? `system:${r.role}:${r.ticket}` : `local:${key}`, cur = manifest.items.find(it => it.id === sid);
    const sameSrc = cur && (cur.source?.sha256 === origSha || (cur.kind === 'system' && [cur, ...(cur.history ?? [])].some(v => v.source?.inbox_path === key && v.source?.sha256 === origSha)));
    const label = cur?.label ?? uniqueLabel(manifest.items, sid, r ? `${r.role}-${r.ticket}` : path.posix.basename(key, path.posix.extname(key)), prePlanned);
    if (ext === '.docx') {
      const readingMissing = Boolean(sameSrc && cur.reading?.path && fileDigest(path.join(featureDir, ...cur.reading.path.split('/'))) !== cur.reading.sha256);
      const assetsMissing = Boolean(sameSrc && (cur.assets ?? []).some(a => fileDigest(path.join(featureDir, ...a.path.split('/'))) !== a.sha256));
      if (!sameSrc || readingMissing || assetsMissing) {
        try {
          const converted = runDocxSvg(['--convert', full, '--asset-ref', '@media']);
          stagedDocx.set(key, converted);
          const mediaEntries = Object.entries(converted.media_base64 ?? {}).sort((a, b) => cmpStr(a[0], b[0]));
          if (!sameSrc && cls === 'IMAGES' && !mediaEntries.length) {
            problems.push(`「${key}」归为 IMAGES（只抽图）但文档内没有图片`);
          }
          if (!sameSrc) {
            const ver = (cur?.version ?? 0) + 1, hereDir = `.backups/local/${cls}`;
            const folder = `assets/${derivedName(r ? label : key)}`, mNames = {};
            for (const [mName, b64] of mediaEntries) {
              const mBuf = Buffer.from(b64, 'base64'), mRel = `${folder}/${storedName(mName, mBuf)}`;
              mNames[mName] = mRel;
              stageCheckWriteOnce(mRel, mBuf);
            }
            stageCheckWriteOnce(keptPath(key, blob), blob);
            if (cls !== 'IMAGES') {
              const md = relinkMd(converted.text, p => (p.startsWith('@media/') && mNames[p.slice(7)] ? path.posix.relative(hereDir, mNames[p.slice(7)]) : null));
              stageCheckWriteOnce(readPath(cls, label, ver, '.md'), Buffer.from(md.endsWith('\n') ? md : `${md}\n`, 'utf-8'));
            }
          }
        } catch (err) {
          problems.push(`「${key}」文档转换失败：${err.message}`);
        }
      }
    } else if (!sameSrc && !MD_EXTS.has(ext)) {
      if (IMG_EXTS.has(ext)) {
        stageCheckWriteOnce(`assets/ux/${storedName(path.basename(full), blob)}`, blob);
      } else {
        const ver = (cur?.version ?? 0) + 1;
        stageCheckWriteOnce(keptPath(key, blob), blob);
        stageCheckWriteOnce(readPath(cls, label, ver, ext || '.md'), blob);
      }
    }
  }
  for (const [rel, d] of directMap.entries()) {
    const id = `direct:${rel}`, cur = manifest.items.find(it => it.id === id);
    if (cur?.source?.sha256 === d.sha) continue;
    const label = uniqueLabel(manifest.items, id, `${path.posix.basename(rel, '.md')}-直接`, prePlanned);
    stageCheckWriteOnce(readPath(d.cls, label, (cur?.version ?? 0) + 1, '.md'), d.buf);
  }
  if (problems.length) {
    throw new MaterialError(problems.join('\n'));
  }

  // 第二阶段：使用已转换缓冲发布落盘（不重复转换），记录真实已写路径供异常恢复
  const writtenPaths = [];
  const safeWriteOnce = (rel, buf) => {
    const wrote = writeOnce(featureDir, rel, buf);
    if (wrote) writtenPaths.push(rel);
    return wrote;
  };

  try {
    const destByInboxKey = new Map();
    for (const it of manifest.items) {
      const ik = it.source?.inbox_path;
      const dst = it.reading?.path ?? it.assets?.[0]?.path ?? it.source?.path ?? null;
      if (ik && dst) destByInboxKey.set(ik, dst);
    }
    const planned = new Map(), imported = [], reused = [], meetings = [], mdEntries = [];
    for (const [key, full] of sortedEntries) {
      const ext = path.extname(full).toLowerCase(), r = receipts[key], cls = r?.role ?? classify[key];
      if (cls === 'MEETING') {
        const m = saveMeetingVersion(featureDir, full, key, { preConverted: stagedDocx.get(key) ?? null }), sid = `meeting:${key}`, cur = manifest.items.find(it => it.id === sid);
        if (!m.reused) writtenPaths.push(m.origRel, m.rawRel, ...m.assets.map(a => a.path));
        if (cur && cur.source?.sha256 === m.sha) { reused.push({ file: key, id: sid, version: cur.version }); continue; }
        meetings.push(m.folderRel); imported.push(key);
        const ver = (cur?.version ?? 0) + 1;
        manifest.items = [...manifest.items.filter(it => it.id !== sid), { id: sid, kind: 'meeting', class: 'MEETING', version: ver, dir: m.folderRel, sha256: m.sha, acquired_at: nowIso(), source: { path: m.origRel, inbox_path: key, sha256: m.sha, file: path.basename(full) }, reading: { path: m.rawRel, sha256: m.rawSha }, assets: m.assets, history: cur ? [...(cur.history ?? []), { ...cur, history: undefined }] : [] }];
        continue;
      }
      const blob = fs.readFileSync(full), origSha = sha256Hex(blob), sid = r ? `system:${r.role}:${r.ticket}` : `local:${key}`, cur = manifest.items.find(it => it.id === sid);
      const sameSrc = cur && (cur.source?.sha256 === origSha || (cur.kind === 'system' && [cur, ...(cur.history ?? [])].some(v => v.source?.inbox_path === key && v.source?.sha256 === origSha)));
      const label = cur?.label ?? uniqueLabel(manifest.items, sid, r ? `${r.role}-${r.ticket}` : path.posix.basename(key, path.posix.extname(key)), planned);
      if (MD_EXTS.has(ext)) {
        mdEntries.push({ key, full, ext, r, cls, sid, blob, origSha, cur, label, sameSrc });
        continue;
      }
      if (sameSrc) {
        const repaired = [];
        if (cur.source?.path && fileDigest(path.join(featureDir, ...cur.source.path.split('/'))) !== cur.source.sha256) {
          safeWriteOnce(cur.source.path, blob);
          repaired.push(cur.source.path);
        }
        const readingMissing = Boolean(cur.reading?.path && fileDigest(path.join(featureDir, ...cur.reading.path.split('/'))) !== cur.reading.sha256);
        const assetsMissing = (cur.assets ?? []).some(a => fileDigest(path.join(featureDir, ...a.path.split('/'))) !== a.sha256);
        if (readingMissing || assetsMissing) {
          if (IMG_EXTS.has(ext) && cur.assets?.[0]?.path) {
            safeWriteOnce(cur.assets[0].path, blob);
            repaired.push(cur.assets[0].path);
          } else if (ext === '.docx') {
            const converted = stagedDocx.get(key) ?? runDocxSvg(['--convert', full, '--asset-ref', '@media']);
            const folder = `assets/${derivedName(r ? label : key)}`, mNames = {};
            for (const [mName, b64] of Object.entries(converted.media_base64 ?? {}).sort((a, b) => cmpStr(a[0], b[0]))) {
              const mBuf = Buffer.from(b64, 'base64'), mRel = `${folder}/${storedName(mName, mBuf)}`;
              mNames[mName] = mRel;
              if (fileDigest(path.join(featureDir, ...mRel.split('/'))) !== sha256Hex(mBuf)) {
                safeWriteOnce(mRel, mBuf);
                repaired.push(mRel);
              }
            }
            if (readingMissing && cur.reading?.path) {
              const hereDir = path.posix.dirname(cur.reading.path);
              const md = relinkMd(converted.text, p => (p.startsWith('@media/') && mNames[p.slice(7)] ? path.posix.relative(hereDir, mNames[p.slice(7)]) : null));
              const rBuf = Buffer.from(md.endsWith('\n') ? md : `${md}\n`, 'utf-8');
              safeWriteOnce(cur.reading.path, rBuf);
              repaired.push(cur.reading.path);
            }
          } else if (readingMissing && cur.reading?.path) {
            safeWriteOnce(cur.reading.path, blob);
            repaired.push(cur.reading.path);
          }
        }
        reused.push({ file: key, id: sid, version: cur.version, ...(repaired.length ? { repaired } : {}) });
        continue;
      }
      const ver = (cur?.version ?? 0) + 1, hereDir = `.backups/local/${cls}`, assets = [];
      let origRel = keptPath(key, blob), readingObj = null;
      if (IMG_EXTS.has(ext)) {
        origRel = `assets/ux/${storedName(path.basename(full), blob)}`;
        safeWriteOnce(origRel, blob);
        assets.push({ path: origRel, sha256: origSha, role: 'image' });
      } else if (ext === '.docx') {
        const converted = stagedDocx.get(key), folder = `assets/${derivedName(r ? label : key)}`, mNames = {};
        for (const [mName, b64] of Object.entries(converted.media_base64 ?? {}).sort((a, b) => cmpStr(a[0], b[0]))) {
          const mBuf = Buffer.from(b64, 'base64'), mRel = `${folder}/${storedName(mName, mBuf)}`;
          safeWriteOnce(mRel, mBuf); assets.push({ path: mRel, sha256: sha256Hex(mBuf), role: 'image' }); mNames[mName] = mRel;
        }
        if (cls === 'IMAGES' && !assets.length) throw new MaterialError(`「${key}」归为 IMAGES（只抽图）但文档内没有图片`);
        safeWriteOnce(origRel, blob);
        if (cls !== 'IMAGES') {
          let md = relinkMd(converted.text, p => (p.startsWith('@media/') && mNames[p.slice(7)] ? path.posix.relative(hereDir, mNames[p.slice(7)]) : null));
          const rRel = readPath(cls, label, ver, '.md'), rBuf = Buffer.from(md.endsWith('\n') ? md : `${md}\n`, 'utf-8');
          safeWriteOnce(rRel, rBuf); readingObj = { path: rRel, sha256: sha256Hex(rBuf) };
        }
      } else {
        safeWriteOnce(origRel, blob);
        const rRel = readPath(cls, label, ver, ext || '.md');
        safeWriteOnce(rRel, blob); readingObj = { path: rRel, sha256: origSha };
      }
      const meta = r ? { path: origRel, inbox_path: key, sha256: origSha, ticket: r.ticket, role: r.role, title: r.title, reqNo: r.reqNo, parentNo: r.parentNo, rrNo: r.rrNo, fetchedAt: r.fetchedAt, batch: r.batch } : { path: origRel, inbox_path: key, sha256: origSha };
      manifest.items = [...manifest.items.filter(it => it.id !== sid), { id: sid, kind: r ? 'system' : 'local', class: cls, label, version: ver, dir: `${label}-v${ver}`, sha256: readingObj?.sha256 ?? origSha, acquired_at: nowIso(), source: Object.fromEntries(Object.entries(meta).filter(([, v]) => v !== undefined)), reading: readingObj, assets, history: cur ? [...(cur.history ?? []), { ...cur, history: undefined }] : [] }];
      destByInboxKey.set(key, readingObj?.path ?? assets[0]?.path ?? origRel);
      imported.push(key);
    }
    const mdChanged = new Set(mdEntries.filter(e => !e.sameSrc).map(e => e.key));
    const mdByKey = new Map(mdEntries.map(e => [e.key, e]));
    const activeMdPath = (k) => {
      const m = mdByKey.get(k);
      if (!m) return destByInboxKey.get(k) ?? null;
      if (mdChanged.has(k) || !m.cur?.reading?.path) return readPath(m.cls, m.label, (m.cur?.version ?? 0) + 1, m.ext || '.md');
      return m.cur.reading.path;
    };
    const renderMdBuf = (m) => {
      const fromDir = path.posix.dirname(m.key), toRel = activeMdPath(m.key), toDir = path.posix.dirname(toRel);
      const md = relinkMd(m.blob.toString('utf-8'), (p) => {
        const targetKey = path.posix.normalize(path.posix.join(fromDir, p));
        const dst = activeMdPath(targetKey);
        return dst ? path.posix.relative(toDir, dst) : null;
      });
      return { rRel: toRel, rBuf: Buffer.from(md.endsWith('\n') ? md : `${md}\n`, 'utf-8') };
    };
    for (let grew = true; grew;) {
      grew = false;
      for (const m of mdEntries) {
        if (mdChanged.has(m.key)) continue;
        if (sha256Hex(renderMdBuf(m).rBuf) !== m.cur?.reading?.sha256) { mdChanged.add(m.key); grew = true; }
      }
    }
    for (const m of mdEntries) {
      if (!mdChanged.has(m.key)) {
        const repaired = [];
        if (m.cur?.source?.path && fileDigest(path.join(featureDir, ...m.cur.source.path.split('/'))) !== m.cur.source.sha256) {
          safeWriteOnce(m.cur.source.path, m.blob);
          repaired.push(m.cur.source.path);
        }
        if (m.cur?.reading?.path && fileDigest(path.join(featureDir, ...m.cur.reading.path.split('/'))) !== m.cur.reading.sha256) {
          const { rRel, rBuf } = renderMdBuf(m);
          safeWriteOnce(rRel, rBuf);
          repaired.push(rRel);
        }
        reused.push({ file: m.key, id: m.sid, version: m.cur.version, ...(repaired.length ? { repaired } : {}) });
        continue;
      }
      const ver = (m.cur?.version ?? 0) + 1, origRel = keptPath(m.key, m.blob);
      safeWriteOnce(origRel, m.blob);
      const { rRel, rBuf } = renderMdBuf(m), rSha = sha256Hex(rBuf);
      safeWriteOnce(rRel, rBuf);
      const readingObj = { path: rRel, sha256: rSha };
      const meta = m.r ? { path: origRel, inbox_path: m.key, sha256: m.origSha, ticket: m.r.ticket, role: m.r.role, title: m.r.title, reqNo: m.r.reqNo, parentNo: m.r.parentNo, rrNo: m.r.rrNo, fetchedAt: m.r.fetchedAt, batch: m.r.batch } : { path: origRel, inbox_path: m.key, sha256: m.origSha };
      manifest.items = [...manifest.items.filter(it => it.id !== m.sid), { id: m.sid, kind: m.r ? 'system' : 'local', class: m.cls, label: m.label, version: ver, dir: `${m.label}-v${ver}`, sha256: rSha, acquired_at: nowIso(), source: Object.fromEntries(Object.entries(meta).filter(([, v]) => v !== undefined)), reading: readingObj, assets: [], history: m.cur ? [...(m.cur.history ?? []), { ...m.cur, history: undefined }] : [] }];
      imported.push(m.key);
    }
    const direct = [];
    for (const [rel, d] of directMap.entries()) {
      const id = `direct:${rel}`, cur = manifest.items.find(it => it.id === id);
      if (cur?.source?.sha256 === d.sha) {
        if (cur.reading?.path && fileDigest(path.join(featureDir, ...cur.reading.path.split('/'))) !== cur.reading.sha256) {
          safeWriteOnce(cur.reading.path, d.buf);
        }
        continue;
      }
      const label = uniqueLabel(manifest.items, id, `${path.posix.basename(rel, '.md')}-直接`, planned), ver = (cur?.version ?? 0) + 1, readRel = readPath(d.cls, label, ver, '.md');
      safeWriteOnce(readRel, d.buf);
      manifest.items = [...manifest.items.filter(it => it.id !== id), { id, kind: 'direct', class: d.cls, label, version: ver, dir: `${label}-v${ver}`, sha256: d.sha, acquired_at: nowIso(), source: { path: rel, direct_path: rel, sha256: d.sha }, reading: { path: readRel, sha256: d.sha }, assets: [], history: cur ? [...(cur.history ?? []), { ...cur, history: undefined }] : [] }];
      direct.push(rel);
    }
    const { written: drafts, held, heldDetails } = writeCombinedDrafts(featureDir, manifest);
    manifest.items.sort((a, b) => cmpStr(a.id, b.id));
    if (verifiedSelection) {
      const byInboxPath = new Map(manifest.items.filter(it => it.source?.inbox_path).map(it => [it.source.inbox_path, it]));
      const byDirectPath = new Map(manifest.items.filter(it => it.kind === 'direct' && it.source?.direct_path).map(it => [it.source.direct_path, it]));
      const featureRel = relDisplay(projectRoot, featureDir);
      const selectedItems = verifiedSelection.selected_entries.map(ent => {
        if (ent.kind === 'system' || ent.from_receipt) {
          const recIt = ent.receipt_item ?? verifiedSelection.receipt?.items?.find(it => it.origin === ent.path);
          return {
            path: ent.path,
            kind: 'system',
            id: recIt?.role && recIt?.ticket ? `system:${recIt.role}:${recIt.ticket}` : `receipt:${ent.path}`,
            version: recIt?.revision ?? (ent.sha256 ? `sha256:${ent.sha256.slice(0, 12)}` : null),
            role: recIt?.role ?? null,
            ticket: recIt?.ticket ?? null,
            title: recIt?.title ?? null,
            revision: recIt?.revision ?? null,
            authority: recIt?.authority ?? null,
            source_kind: recIt?.source_kind ?? recIt?.role ?? null,
            original_path: recIt?.original_path ?? null,
            original_sha256: ent.sha256,
            readable_path: recIt?.readable_path ?? null,
            readable_sha256: recIt?.readable_sha256 ?? null,
            ...(Array.isArray(recIt?.assets) && recIt.assets.length ? { assets: recIt.assets } : {}),
            usage: ent.usage,
            ...(ent.reason ? { reason: ent.reason } : {}),
            from_receipt: true,
          };
        }
        if (ent.kind === 'direct') {
          const it = byDirectPath.get(ent.path) ?? null;
          return {
            path: ent.path,
            kind: 'direct',
            id: it?.id ?? `direct:${ent.path}`,
            version: it?.version ?? 1,
            class: it?.class ?? ent.direct_item?.cls ?? DIRECT[ent.path] ?? null,
            original_path: `${featureRel}/${ent.path}`,
            original_sha256: it?.source?.sha256 ?? ent.sha256,
            reading_path: it?.reading?.path ? relDisplay(projectRoot, path.join(featureDir, ...it.reading.path.split('/'))) : null,
            reading_sha256: it?.reading?.sha256 ?? null,
            assets: [],
            usage: ent.usage,
            ...(ent.reason ? { reason: ent.reason } : {}),
            from_receipt: false,
          };
        }
        const it = byInboxPath.get(ent.path) ?? null;
        const effectiveUsage = it?.class === 'IMAGES' ? 'images_only' : ent.usage;
        return {
          path: ent.path,
          kind: it?.kind ?? 'local',
          id: it?.id ?? `local:${ent.path}`,
          version: it?.version ?? 1,
          class: it?.class ?? null,
          original_path: it?.source?.path ? relDisplay(projectRoot, path.join(featureDir, ...it.source.path.split('/'))) : null,
          original_sha256: it?.source?.sha256 ?? ent.sha256,
          reading_path: it?.reading?.path ? relDisplay(projectRoot, path.join(featureDir, ...it.reading.path.split('/'))) : null,
          reading_sha256: it?.reading?.sha256 ?? null,
          assets: (it?.assets ?? []).map(a => ({ path: relDisplay(projectRoot, path.join(featureDir, ...a.path.split('/'))), sha256: a.sha256 })),
          usage: effectiveUsage,
          ...(ent.reason ? { reason: ent.reason } : {}),
          from_receipt: false,
        };
      });
      manifest.notes = manifest.notes && typeof manifest.notes === 'object' ? manifest.notes : {};
      manifest.notes.source_selection = {
        locator: verifiedSelection.locator,
        session_ref: verifiedSelection.session_ref,
        user_id: verifiedSelection.user_id,
        decision: verifiedSelection.decision,
        confirmed_at: verifiedSelection.confirmed_at,
        ...(verifiedSelection.receipt ? { receipt: verifiedSelection.receipt } : {}),
        selected_items: selectedItems,
        excluded: verifiedSelection.excluded,
        ...(verifiedSelection.explicit_specs?.length ? { explicit_specs: verifiedSelection.explicit_specs } : {}),
        ...(verifiedSelection.image_decisions.length ? { image_decisions: verifiedSelection.image_decisions } : {}),
      };
    }
    const digestRows = manifest.items.filter(it => it.kind !== 'answer').map(it => (it.kind === 'meeting' ? [it.id, it.source?.sha256] : [it.id, it.source?.sha256, it.reading?.sha256 ?? null, (it.assets ?? []).map(a => a.sha256).sort(cmpStr)])).sort((a, b) => cmpStr(String(a[0]), String(b[0])));
    manifest.digest = `sha256:${sha256Hex(canonicalJson(digestRows)).slice(0, 16)}`;
    atomicWriteJson(path.join(featureDir, 'AR', 'story-src', 'materials.json'), manifest);
    const materialBasis = computeMaterialBasisFromDoc(manifest);
    const inventoryPath = `${posix(path.relative(path.resolve(projectRoot), featureDir))}/AR/story-src/materials.json`;
    return {
      ok: true, feature, digest: manifest.digest, material_basis: materialBasis, inventory_path: inventoryPath,
      imported, reused, meetings, drafts, held, ...(heldDetails.length ? { held_details: heldDetails } : {}), direct,
      ...(verifiedSelection && manifest.notes?.source_selection ? { source_selection: manifest.notes.source_selection, selection_verification: verifiedSelection.verification } : {}),
    };
  } catch (err) {
    if (err instanceof MaterialError) {
      if (writtenPaths.length && !err.details?.written_paths) {
        err.details = { ...(err.details ?? {}), written_paths: writtenPaths };
      }
      throw err;
    }
    throw new MaterialError(`导入写盘中断：${err.message}`, writtenPaths.length ? { written_paths: writtenPaths } : null);
  }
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
    throw new MaterialError(`AR/story-src/materials.json schema=${manifest?.schema ?? '缺失'}，仅支持 schema 1`);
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
