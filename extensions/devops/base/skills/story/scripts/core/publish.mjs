import { createRequire } from 'node:module';
import fs from 'node:fs';
import path from 'node:path';
import {
  extensionRoot, sha256Hex, canonicalJson, resolveAuthorizedPath,
  computeRemoteBaselineSha256, resolveProjectPaths,
} from '../../../../hooks/shared/paths.mjs';
import {
  findManagedDesignRequests, readManagedDesignRequest,
} from '../../../../hooks/shared/framework-access.mjs';
import { evaluateDevopsEntries } from '../../../story-adaptation/scripts/entries.mjs';

const BODY = 'AR-design.md';
const HEX64 = /^[0-9a-f]{64}$/;
const requireChannel = createRequire(import.meta.url);

function channel(root, name) {
  const file = resolveAuthorizedPath(root, [root], path.join(extensionRoot(root), 'devops/adapters/scripts', `${name}.js`));
  if (!fs.existsSync(file)) throw new Error('未配置渠道 ' + file);
  return requireChannel(file);
}

function isSafeRemoteName(name) {
  return typeof name === 'string'
    && Boolean(name.trim())
    && name === name.trim()
    && !/[\\/:]/.test(name)
    && !name.includes('\0')
    && name !== '.'
    && name !== '..'
    && name !== 'review.md'
    && path.basename(name) === name;
}

function hasFramework(root) {
  return fs.existsSync(path.join(root, 'framework', 'harness', 'package.json'));
}

export function readPublishHistory(featureRoot, query = {}) {
  const dir = path.join(featureRoot, 'AR', 'story-src');
  const history = path.join(dir, 'publish-history');
  const sources = fs.existsSync(history)
    ? fs.readdirSync(history).filter(n => n.endsWith('.json')).sort().map(n => path.join(history, n))
    : [];
  const current = path.join(dir, 'publish.json');
  if (fs.existsSync(current)) sources.push(current);
  const operations = new Map();
  const expectedFeature = query.feature ?? (path.basename(featureRoot) === 'component-design' ? null : path.basename(featureRoot));
  for (const file of sources) {
    const record = JSON.parse(fs.readFileSync(resolveAuthorizedPath(featureRoot, [dir], file), 'utf8'));
    if (record.schema !== 1 || (expectedFeature && record.feature && record.feature !== expectedFeature)) {
      throw new Error('渠道记录身份错误：' + file);
    }
    for (const kind of ['archive', 'restore']) {
      const op = record[kind];
      if (!op) continue;
      if (!op.id || !op.items || Array.isArray(op.items)) throw new Error('渠道操作缺少身份或目标：' + file);
      const key = `${kind}/${op.id}`;
      const entry = { ...op, kind, seq: op.seq ?? record.seq };
      const other = operations.get(key);
      if (other && canonicalJson(other) !== canonicalJson(entry)) throw new Error('同一操作出现不同记录 ' + key);
      operations.set(key, entry);
    }
  }
  const target = query.target ?? BODY;
  const observed = op => op.items[target]?.readback;
  const stamp = op => Date.parse(observed(op)?.at ?? op.completed_at) || 0;
  const all = [...operations.values()].sort((a, b) => (
    Number.isInteger(a.seq) && Number.isInteger(b.seq) ? a.seq - b.seq : stamp(a) - stamp(b)
  ));
  const confirmed = all.filter(op => HEX64.test(String(observed(op)?.sha256 ?? '')));
  const pending = all.filter(op => Object.values(op.items).some(it => !it.readback && (it.written_at || it.pending)));
  const archives = confirmed.filter(op => {
    const item = op.items[target];
    const original = item.before?.sha256;
    if (op.kind !== 'archive' || item.mode === 'verify_readback' || !item.before?.path
      || !HEX64.test(String(original ?? '')) || original === item.local_sha256
      || item.local_sha256 !== observed(op).sha256) return false;
    return Boolean(item.written_at || (item.readback.after_pending && item.expected_remote_sha256 === original));
  });
  const archive = query.archive_id ? archives.find(op => op.id === query.archive_id) : archives.at(-1);
  return {
    all,
    last_confirmed: confirmed.at(-1) ?? null,
    pending,
    archive: archive ?? null,
    before: archive?.items[target].before ?? null,
  };
}

function relatedOutputRoots(root, locator, primaryRoot) {
  const roots = new Set([path.resolve(primaryRoot)]);
  try {
    const def = resolveProjectPaths(root, locator).featureRoot;
    if (fs.existsSync(def)) roots.add(path.resolve(def));
  } catch {}
  if (hasFramework(root)) {
    try {
      for (const row of findManagedDesignRequests(root, { feature: locator, locator })) {
        const reqDir = path.dirname(path.resolve(root, row.request_file));
        if (fs.existsSync(reqDir)) roots.add(path.resolve(reqDir));
        if (row.publication_file) {
          try {
            const pub = JSON.parse(fs.readFileSync(path.resolve(root, row.publication_file), 'utf8'));
            if (typeof pub?.output_root === 'string' && pub.output_root.trim()) {
              const outAbs = path.resolve(root, pub.output_root);
              if (fs.existsSync(outAbs)) roots.add(outAbs);
            }
          } catch {}
        }
      }
    } catch {}
  }
  return [...roots];
}

function findCrossRootPending(root, locator, primaryRoot) {
  const found = [];
  for (const dir of relatedOutputRoots(root, locator, primaryRoot)) {
    try {
      const h = readPublishHistory(dir, { feature: locator });
      for (const op of h.pending) found.push({ root: dir, op });
    } catch {
      // 其他根如有损坏记录则视为状态未知，阻断并发新写
      found.push({ root: dir, op: { corrupt: true } });
    }
  }
  return found;
}

function findCrossRootConfirmedSameRemote(root, locator, primaryRoot, docSha, attachments) {
  const wanted = attachments.map(({ remote_name, sha256 }) => ({ remote_name, sha256 }))
    .sort((a, b) => (a.remote_name < b.remote_name ? -1 : a.remote_name > b.remote_name ? 1 : 0));
  for (const dir of relatedOutputRoots(root, locator, primaryRoot)) {
    let h;
    try { h = readPublishHistory(dir, { feature: locator }); } catch { continue; }
    for (const op of [...h.all].reverse()) {
      if (op.kind !== 'archive' || op.status === 'not_written') continue;
      if (op.items?.[BODY]?.readback?.sha256 !== docSha) continue;
      const cr = op.composite_readback;
      if (cr?.document?.sha256 === docSha && Array.isArray(cr.attachments)
        && wanted.every(w => cr.attachments.some(a => a.remote_name === w.remote_name && a.sha256 === w.sha256))) {
        return { root: dir, op };
      }
      if (!wanted.length && op.items?.[BODY]?.readback?.revision) {
        return { root: dir, op };
      }
    }
  }
  return null;
}

export function publicationStatus(paths, values = null) {
  const history = readPublishHistory(paths.featureRoot, { feature: paths.feature });
  const story = fs.existsSync(paths.storyPath) ? sha256Hex(fs.readFileSync(paths.storyPath)) : null;
  const remote = history.last_confirmed?.items[BODY]?.readback?.sha256;
  const out = { ...history, story_sha256: story, matches_readback: Boolean(story && remote === story) };
  if (hasFramework(paths.root)) {
    try {
      const explicitRequest = values?.get('--request-file') || null;
      const rows = findManagedDesignRequests(paths.root, { feature: paths.feature, locator: paths.feature, requestFile: explicitRequest });
      out.candidates = rows.map(row => {
        const bpId = row.subject_id || paths.feature;
        try {
          const detail = readManagedDesignRequest(paths.root, { blueprintId: bpId, requestFile: row.request_file });
          return {
            request_file: detail.request_file,
            subject_id: bpId,
            locator: row.locator,
            output_root: detail.publication_doc?.output_root ?? detail.publication?.output_root ?? null,
            document: detail.publication_doc?.draft?.document ?? null,
            attachments: detail.attachments,
            review_required: detail.publication?.review_required ?? null,
            bindings_ready: detail.publication?.bindings_ready ?? null,
            mode: detail.publication?.mode ?? null,
            completion: detail.completion,
            archive_pending: detail.archive_pending,
          };
        } catch (e) {
          return { request_file: row.request_file, subject_id: bpId, locator: row.locator, error: String(e?.message ?? e) };
        }
      });
    } catch (e) {
      out.candidates_error = String(e?.message ?? e);
    }
  }
  return out;
}

const waiting = (reason, unlock_condition, extra = {}) => ({ status: 'waiting', reason, unlock_condition, ...extra });
const unknown = () => waiting('write_state_unknown', '原操作写入状态尚不可核，请在有权查询时核实本单读回，再续办同一请求。');

function validatePayloadShape(payload) {
  const { locator, subject_id, request_file, basis, document, attachments, baseline } = payload;
  if (typeof locator !== 'string' || !locator.trim()) return '缺有效 locator';
  if (typeof subject_id !== 'string' || !subject_id.trim()) return '缺有效 subject_id';
  if (typeof request_file !== 'string' || !request_file.trim()) return '缺有效 request_file';
  if (!basis || typeof basis !== 'object' || !['trivial', 'compact', 'full'].includes(basis.kind) || !HEX64.test(String(basis.sha256 ?? ''))) {
    return 'basis 无效';
  }
  if (!document || typeof document.path !== 'string' || !document.path.trim() || !HEX64.test(String(document.sha256 ?? ''))) {
    return 'document 无效';
  }
  if (!Array.isArray(attachments)) return 'attachments 须为数组';
  const seen = new Set();
  for (const att of attachments) {
    if (!att || typeof att.path !== 'string' || !att.path.trim() || !isSafeRemoteName(att.remote_name) || !HEX64.test(String(att.sha256 ?? ''))) {
      return 'attachments 项无效或远端名越界';
    }
    if (seen.has(att.remote_name)) return `attachments 存在重名项 ${att.remote_name}`;
    seen.add(att.remote_name);
  }
  if (!baseline || typeof baseline.revision !== 'string' || !baseline.revision.trim() || !HEX64.test(String(baseline.sha256 ?? ''))) {
    return 'baseline 无效';
  }
  return null;
}

function checkLocalDeliverables(root, featureRoot, document, attachments, basis, authorizedSourceShas = null) {
  const docAbs = resolveAuthorizedPath(root, [featureRoot], path.resolve(root, document.path));
  if (!fs.existsSync(docAbs) || !fs.statSync(docAbs).isFile()) {
    return { ok: false, reason: 'document_missing', message: `本地正文缺失：${document.path}` };
  }
  const docBuf = fs.readFileSync(docAbs);
  const docSha = sha256Hex(docBuf);
  if (docSha !== document.sha256) {
    return { ok: false, reason: 'document_changed', message: `本地正文与本次授权摘要不符：${document.path}` };
  }
  const docText = docBuf.toString('utf8');
  const dedicatedDir = path.resolve(featureRoot, 'AR', 'attachments');
  const authorizedNames = new Set();
  const authorizedAttachmentAbs = new Set();
  const checkedAttachments = [];
  for (const att of attachments) {
    if (!isSafeRemoteName(att.remote_name)) {
      return { ok: false, reason: 'invalid_attachment_name', message: `非法远端附件名：${att.remote_name}` };
    }
    if (authorizedNames.has(att.remote_name)) {
      return { ok: false, reason: 'duplicate_attachment_name', message: `重复远端附件名：${att.remote_name}` };
    }
    authorizedNames.add(att.remote_name);
    const abs = resolveAuthorizedPath(root, [root], path.resolve(root, att.path));
    if (!fs.existsSync(abs) || !fs.statSync(abs).isFile()) {
      return { ok: false, reason: 'attachment_missing', message: `应传附件缺失：${att.path}` };
    }
    const actualSha = sha256Hex(fs.readFileSync(abs));
    if (actualSha !== att.sha256) {
      return { ok: false, reason: 'attachment_changed', message: `应传附件字节与本次授权摘要不符：${att.path}` };
    }
    if (att.remote_name === 'design-review.md') {
      if (!basis?.design?.review_sha256 || actualSha !== basis.design.review_sha256) {
        return { ok: false, reason: 'design_review_mismatch', message: '设计评审附件摘要与当前正式设计 review_sha256 不一致' };
      }
    }
    // 专属 AR/attachments/ 目录只接设计评审稿（已核 review_sha256）、正文直接引用的件或已授权原件的同字节副本
    const inDedicated = path.resolve(abs).startsWith(dedicatedDir + path.sep);
    if (inDedicated && att.remote_name !== 'design-review.md') {
      const referencedInStory = docText.includes(`attachments/${att.remote_name}`);
      const matchesSource = Boolean(authorizedSourceShas && authorizedSourceShas.has(actualSha));
      if (!referencedInStory && !matchesSource) {
        return {
          ok: false,
          reason: 'unapproved_attachment',
          message: `AR/attachments/${att.remote_name} 既非本单正文引用也非已授权原件同字节副本，拒绝照单全传`,
        };
      }
    }
    authorizedAttachmentAbs.add(path.resolve(abs));
    checkedAttachments.push({ ...att, abs });
  }
  // 专属附件目录若存在未在本次清单中的未获准旧件，写前保留原件并拒绝照单全传
  if (fs.existsSync(dedicatedDir) && fs.statSync(dedicatedDir).isDirectory()) {
    const extras = [];
    for (const entry of fs.readdirSync(dedicatedDir, { withFileTypes: true }).sort((a, b) => a.name.localeCompare(b.name))) {
      if (!entry.isFile()) continue;
      const full = path.resolve(dedicatedDir, entry.name);
      if (!authorizedAttachmentAbs.has(full)) extras.push(entry.name);
    }
    if (extras.length) {
      return {
        ok: false,
        reason: 'unapproved_attachment',
        message: `AR/attachments/ 含未获准文件（${extras.join('、')}），请核对并清理或明确授权后重试`,
      };
    }
  }
  return { ok: true, docAbs, checkedAttachments };
}

function buildReferenceEvidence(attachments) {
  if (!attachments.length) return 'local-directory-channel: verified exact body readback';
  const summary = attachments
    .map(a => `${a.remote_name}@${String(a.sha256).slice(0, 12)}`)
    .sort()
    .join(', ');
  return `local-directory-channel: verified attachments [${summary}]`;
}

function buildCompositeReadback(rawReadback, expectedAttachments, needsRefEvidence) {
  if (!rawReadback || typeof rawReadback.revision !== 'string' || !rawReadback.revision.trim()) return null;
  const docSha = rawReadback.document?.sha256 ?? rawReadback.document_sha256 ?? null;
  if (!HEX64.test(String(docSha ?? ''))) return null;
  const atts = Array.isArray(rawReadback.attachments) ? rawReadback.attachments : [];
  const normalized = atts
    .filter(a => a && isSafeRemoteName(a.remote_name) && HEX64.test(String(a.sha256 ?? '')))
    .map(a => ({ remote_name: a.remote_name, sha256: a.sha256 }))
    .sort((a, b) => (a.remote_name < b.remote_name ? -1 : a.remote_name > b.remote_name ? 1 : 0));
  if (normalized.length !== atts.length) return null;
  for (const want of expectedAttachments) {
    if (!normalized.some(a => a.remote_name === want.remote_name && a.sha256 === want.sha256)) return null;
  }
  const compositeSha = computeRemoteBaselineSha256(docSha, normalized);
  const out = {
    revision: rawReadback.revision,
    sha256: compositeSha,
    document: { sha256: docSha },
    attachments: normalized,
  };
  if (needsRefEvidence || expectedAttachments.length > 0) {
    out.reference_evidence = rawReadback.reference_evidence || buildReferenceEvidence(expectedAttachments);
  }
  return out;
}

function writeOrVerifyReceipt(receiptAbs, actual) {
  if (fs.existsSync(receiptAbs)) {
    try {
      const existing = JSON.parse(fs.readFileSync(receiptAbs, 'utf8'));
      return canonicalJson(existing) === canonicalJson(actual);
    } catch {
      return false;
    }
  }
  fs.mkdirSync(path.dirname(receiptAbs), { recursive: true });
  const tmp = `${receiptAbs}.${process.pid}.tmp`;
  fs.writeFileSync(tmp, `${JSON.stringify(actual, null, 2)}\n`, { flag: 'wx' });
  try { fs.renameSync(tmp, receiptAbs); } finally { fs.rmSync(tmp, { force: true }); }
  return true;
}

function persistCompositeReadback(featureRoot, opId, compositeReadback) {
  const pubFile = path.join(featureRoot, 'AR', 'story-src', 'publish.json');
  if (!fs.existsSync(pubFile)) return;
  try {
    const pub = JSON.parse(fs.readFileSync(pubFile, 'utf8'));
    if (pub?.archive?.id === opId) {
      pub.archive.composite_readback = compositeReadback;
      const tmp = `${pubFile}.${process.pid}.tmp`;
      fs.writeFileSync(tmp, `${JSON.stringify(pub, null, 2)}\n`, 'utf8');
      fs.renameSync(tmp, pubFile);
    }
  } catch {}
}

function buildArchiveItems(featureRoot, docAbs, docSha, checkedAttachments, liveScope) {
  const liveAttMap = new Map((liveScope?.attachments ?? []).map(a => [a.remote_name, a.sha256]));
  const docRel = path.relative(featureRoot, docAbs).split(path.sep).join('/');
  const items = {
    [BODY]: {
      local_path: docRel,
      local_sha256: docSha,
      remote_path: 'design.md',
      expected_remote_sha256: liveScope?.document_sha256 ?? null,
      mode: 'write',
    },
  };
  for (const att of checkedAttachments) {
    items[att.remote_name] = {
      local_path: att.path,
      local_path_base: 'project_root',
      local_sha256: att.sha256,
      remote_path: att.remote_name,
      expected_remote_sha256: liveAttMap.get(att.remote_name) ?? null,
      mode: 'write',
      binary: true,
    };
  }
  return items;
}

export async function managedArchive(input) {
  const {
    project_root: root, output_root, feature_dir, receipt_path, recover_only, operation_id,
    locator, subject_id, request_file, basis, document, attachments, baseline,
  } = input ?? {};
  const payload = { locator, subject_id, request_file, basis, document, attachments, baseline };
  if (typeof recover_only !== 'boolean' || typeof root !== 'string' || !root.trim() || typeof receipt_path !== 'string') {
    return unknown();
  }
  if (validatePayloadShape(payload)) return unknown();
  const computedOpId = sha256Hex(canonicalJson(payload));
  if (operation_id && operation_id !== computedOpId) return unknown();

  const targetDirInput = output_root ?? feature_dir;
  if (typeof targetDirInput !== 'string' || !targetDirInput.trim()) return unknown();
  const feature = resolveAuthorizedPath(root, [root], path.resolve(root, targetDirInput));
  const request = resolveAuthorizedPath(root, [root], path.resolve(root, request_file));
  const receipt = resolveAuthorizedPath(root, [path.dirname(request)], path.resolve(root, receipt_path));
  if (path.dirname(receipt) !== path.dirname(request) || !receipt.endsWith('.receipt.json')) return unknown();

  const history = readPublishHistory(feature, { feature: locator });
  const matched = history.all.filter(op => op.kind === 'archive' && (
    op.operation_id === computedOpId
    || (op.payload && canonicalJson(op.payload) === canonicalJson(payload))
  ));
  const sent = matched.filter(op => op.status !== 'not_written');

  // 1) 已有同操作发送记录：优先核查/恢复，不重发、不覆盖备份
  if (sent.length) {
    if (sent.length !== 1) return unknown();
    let op = sent[0];
    const adapter = channel(root, 'archive');
    if (history.pending.includes(op)) {
      if (!adapter.recoverOne || !op.items?.[BODY]?.local_sha256) return unknown();
      await adapter.recoverOne(locator, undefined, 'archive', op.id, { featureRoot: feature });
      op = readPublishHistory(feature, { feature: locator }).all.find(row => row.kind === 'archive' && row.id === op.id);
    }
    if (!op || Object.values(op.items).some(it => !it.readback || (it.local_sha256 && it.readback.sha256 !== it.local_sha256))) {
      return unknown();
    }
    const bodyReadback = op.items[BODY]?.readback;
    if (!bodyReadback?.revision?.trim() || bodyReadback.sha256 !== document.sha256) return unknown();

    let rawComposite = op.composite_readback ?? null;
    if (!rawComposite) {
      if (typeof adapter.readRemoteScope === 'function') {
        try {
          const live = await adapter.readRemoteScope(locator, undefined);
          if (live?.document_sha256 === document.sha256) rawComposite = live;
        } catch {}
      }
      if (!rawComposite && attachments.length === 0) {
        rawComposite = { revision: bodyReadback.revision, document: { sha256: document.sha256 }, attachments: [] };
      }
    }
    const compositeReadback = buildCompositeReadback(rawComposite, attachments, attachments.length > 0);
    if (!compositeReadback) return unknown();
    const actual = {
      operation_id: computedOpId,
      payload,
      expected_document_sha256: document.sha256,
      readback: compositeReadback,
    };
    if (!writeOrVerifyReceipt(receipt, actual)) return unknown();
    return { status: 'success', receipt: receipt_path };
  }

  // 2) 同单号跨输出根若有其他待核写入，先停写防并发
  const crossPending = findCrossRootPending(root, locator, feature);
  if (crossPending.length) return unknown();

  // 3) 仅查证旧操作
  if (recover_only) {
    return matched.length
      ? waiting('not_written', '此前未发出写入，可清除原待办后按当前稿继续。')
      : unknown();
  }

  const adapter = channel(root, 'archive');
  const recordUnsent = () => {
    if (matched.length || !adapter.recordNotWritten) return;
    resolveAuthorizedPath(root, [feature], path.join(feature, 'AR', 'story-src', 'publish-history'));
    adapter.recordNotWritten(feature, payload, locator);
  };

  // 4) 受管新写前先核同一安装实际启用的企业规则、写作、独审和归档动作
  const authorizedSourceShas = new Set();
  if (hasFramework(root)) {
    const entries = evaluateDevopsEntries(root, null, { purpose: 'archive' });
    const policyRow = entries.selected_bindings.find(b => b.id === 'story-policy');
    if (!['ready', 'not_adapted'].includes(entries.status) || entries.problems.length > 0) {
      recordUnsent();
      return waiting('binding_unavailable', `本单归档所需安装绑定未就位（${entries.status}），保留原件，未发送。`);
    }
    if (!policyRow || !policyRow.selected || !policyRow.scheduled) {
      recordUnsent();
      return waiting('policy_required', '当前安装尚未启用企业独审成文规则（story-policy），受管归档未开放，保留原件，未发送。');
    }

    // 核原生同版独立审读结论
    let managed;
    try {
      managed = readManagedDesignRequest(root, { blueprintId: subject_id, requestFile: request_file });
    } catch {
      recordUnsent();
      return waiting('review_required', '无法读取本单原生请求与同版独立审读记录，保留原件，未发送。');
    }
    const draft = managed.publication_doc?.draft;
    const review = managed.publication_doc?.review;
    const reviewOk = Boolean(
      !managed.stale
      && !managed.origin_gap
      && managed.publication?.bindings_ready === true
      && managed.publication?.review_required === true
      && draft?.document?.sha256 === document.sha256
      && review?.verdict?.status === 'ready'
      && canonicalJson(managed.attachments) === canonicalJson(attachments),
    );
    if (!reviewOk) {
      recordUnsent();
      return waiting('review_required', '当前稿件或附件尚未取得同版原生独立审读通过结论，保留原件，未发送。');
    }
    for (const ref of [...(managed.source_refs ?? []), ...(managed.material_sources ?? [])]) {
      try {
        const clean = String(ref).split('#', 1)[0];
        const abs = resolveAuthorizedPath(root, [root], path.resolve(root, clean));
        if (fs.existsSync(abs) && fs.statSync(abs).isFile()) authorizedSourceShas.add(sha256Hex(fs.readFileSync(abs)));
      } catch {}
    }
  } else {
    recordUnsent();
    return waiting('review_required', '缺少受管宿主环境，无法核验同版原生独立审读，未发送。');
  }

  // 5) 核实际正文与附件字节及专属目录无未获准旧件
  const localCheck = checkLocalDeliverables(root, feature, document, attachments, basis, authorizedSourceShas);
  if (!localCheck.ok) {
    recordUnsent();
    return waiting(localCheck.reason, `${localCheck.message}。保留现状，未发送。`);
  }

  // 6) 核远端当前受管范围基线（允许认出前次同实物的独立已送达）
  if (typeof adapter.readRemoteScope !== 'function') return unknown();
  let liveScope;
  try {
    liveScope = await adapter.readRemoteScope(locator, undefined);
  } catch {
    recordUnsent();
    return waiting('remote_unavailable', '无法读取远端当前正文与受管附件范围，保留现状，未发送。');
  }

  const sameAsTarget = liveScope.document_sha256 === document.sha256
    && attachments.every(att => liveScope.attachments.some(a => a.remote_name === att.remote_name && a.sha256 === att.sha256));

  if (sameAsTarget && liveScope.sha256 !== baseline.sha256) {
    const priorSame = findCrossRootConfirmedSameRemote(root, locator, feature, document.sha256, attachments);
    if (priorSame) {
      const compositeReadback = buildCompositeReadback(liveScope, attachments, attachments.length > 0);
      if (!compositeReadback) return unknown();
      const actual = {
        operation_id: computedOpId,
        payload,
        expected_document_sha256: document.sha256,
        readback: compositeReadback,
      };
      if (!writeOrVerifyReceipt(receipt, actual)) return unknown();
      return { status: 'success', receipt: receipt_path };
    }
  }

  if (liveScope.sha256 !== baseline.sha256 && !sameAsTarget) {
    recordUnsent();
    return waiting(
      'version_conflict',
      '远端受管范围自取材后已变化，请核对当前远端版本并取得覆盖确认后再继续。',
      { remote_version: { revision: liveScope.revision, sha256: liveScope.sha256 } },
    );
  }

  // 7) 复用渠道条件写、写前备份与逐件读回
  const channelOpId = `op-${computedOpId.slice(0, 24)}`;
  const items = buildArchiveItems(feature, localCheck.docAbs, document.sha256, localCheck.checkedAttachments, liveScope);
  const operation = { id: channelOpId, operation_id: computedOpId, feature: locator, payload, items };
  await adapter.archiveOne(locator, undefined, operation, { featureRoot: feature, projectRoot: root });

  // 8) 读回全部受管范围并写原生回执
  const postScope = await adapter.readRemoteScope(locator, undefined);
  const compositeReadback = buildCompositeReadback(postScope, attachments, attachments.length > 0);
  if (!compositeReadback || compositeReadback.document.sha256 !== document.sha256) {
    return unknown();
  }
  persistCompositeReadback(feature, channelOpId, compositeReadback);
  const actual = {
    operation_id: computedOpId,
    payload,
    expected_document_sha256: document.sha256,
    readback: compositeReadback,
  };
  if (!writeOrVerifyReceipt(receipt, actual)) return unknown();
  return { status: 'success', receipt: receipt_path };
}

export async function publish(paths, flags, values) {
  const { root, feature, featureRoot } = paths;
  resolveAuthorizedPath(root, [root], featureRoot);
  const archiveId = values.get('--archive-id');
  const explicitRequest = values.get('--request-file') || null;
  const history = readPublishHistory(featureRoot, { feature, archive_id: archiveId });
  if (flags.has('--archive') === flags.has('--restore')) throw new Error('归档与恢复须按本次委托单独执行');

  // 1) 待核操作检查（覆盖关联输出根）
  if (history.pending.length) {
    const op = history.pending[0];
    if (history.pending.length !== 1 || op.payload || (op.kind === 'archive') !== flags.has('--archive')
      || (archiveId && (op.kind === 'archive' ? op.id : op.archive_id) !== archiveId) || paths.source !== 'system') {
      return { ok: false, status: 'write_state_unknown', reason: '原操作须由原调用核实，未重传' };
    }
    try {
      return await channel(root, 'archive').recoverOne(feature, values.get('--token'), op.kind, op.id, { featureRoot });
    } catch (error) {
      return { ok: false, status: 'write_state_unknown', reason: error.message };
    }
  }

  // 2) 独立归档分支：只读核对原生已审本地稿与应传集，直接走渠道写入，零新增作者/审读调用
  if (flags.has('--archive')) {
    if (!hasFramework(root)) {
      return { ok: false, ...waiting('review_required', '当前工程未接入受管宿主，无法核验同版独立审读，保留现场，未发送。') };
    }
    const crossPending = findCrossRootPending(root, feature, featureRoot);
    if (crossPending.length) {
      return { ok: false, status: 'write_state_unknown', reason: '同单存在待核渠道写入，请先沿原操作核实，不并发新写' };
    }

    const candidates = findManagedDesignRequests(root, { feature, locator: feature, requestFile: explicitRequest });
    if (!candidates.length) {
      return { ok: false, ...waiting('review_required', '未找到本单对应的原生原请求与同版独立审读记录，保留现场，未发送。') };
    }
    if (candidates.length > 1) {
      return {
        ok: false,
        ...waiting('ambiguous_request', '找到多个候选原请求，请用 --request-file 明确指定后再归档。', {
          candidates: candidates.map(c => c.request_file),
        }),
      };
    }

    const chosen = candidates[0];
    const bpId = chosen.subject_id || feature;
    let managed = readManagedDesignRequest(root, { blueprintId: bpId, requestFile: chosen.request_file });
    if (managed.stale) managed = readManagedDesignRequest(root, { blueprintId: bpId, requestFile: chosen.request_file });
    if (managed.stale) {
      return { ok: false, ...waiting('write_state_unknown', '读取期间出版记录发生变化，请重新核对后再归档。') };
    }
    if (managed.origin_gap) {
      return { ok: false, ...waiting('review_required', `原请求依据存在缺口（${managed.origin_gap}），保留现场，未发送。`) };
    }
    if (managed.archive_pending) {
      return { ok: false, ...waiting('managed_archive_pending', '原请求已有受管归档待办，请沿原请求核进度，不并发新写。') };
    }
    if (managed.publication?.mode === 'archive' && !managed.completion?.complete) {
      return { ok: false, ...waiting('managed_archive_required', '原请求意图为受管归档且尚待交付，请由原生归档动作接手，不另发独立归档。') };
    }
    const pub = managed.publication;
    const comp = managed.completion;
    const draft = managed.publication_doc?.draft;
    if (!pub?.bindings_ready || pub.review_required !== true) {
      return { ok: false, ...waiting('review_required', '当前本单未落实有效独立审读义务（review_required 不成立），保留现场，未发送。') };
    }
    if (!comp?.required || !comp?.complete || !['local', 'archived'].includes(comp.result?.status)) {
      return { ok: false, ...waiting('review_required', '当前稿件尚未通过同版原生独立审读或已换版未审，保留现场，未发送。') };
    }
    if (!draft?.document?.path || !HEX64.test(String(draft.document.sha256 ?? ''))) {
      return { ok: false, ...waiting('review_required', '出版记录缺少已核正文路径与摘要，保留现场，未发送。') };
    }

    const wantedSha = values.get('--sha256') || null;
    if (wantedSha && wantedSha !== draft.document.sha256) {
      return { ok: false, ...waiting('review_required', '指定的 --sha256 与当前已审正文摘要不一致，保留现场，未发送。') };
    }

    const outputRootRel = managed.publication_doc?.output_root ?? pub.output_root ?? paths.featureRel;
    const outputRootAbs = resolveAuthorizedPath(root, [root], path.resolve(root, outputRootRel));
    const pubFileAbs = managed.publication_file ? path.resolve(root, managed.publication_file) : null;
    const pubBeforeBytes = pubFileAbs && fs.existsSync(pubFileAbs) ? fs.readFileSync(pubFileAbs) : null;

    const localCheck = checkLocalDeliverables(root, outputRootAbs, draft.document, managed.attachments, null);
    if (!localCheck.ok) {
      return { ok: false, ...waiting('review_required', `${localCheck.message}。保留现场，未发送。`) };
    }
    if (pubFileAbs && pubBeforeBytes) {
      const pubAfterBytes = fs.existsSync(pubFileAbs) ? fs.readFileSync(pubFileAbs) : null;
      if (!pubAfterBytes || !pubBeforeBytes.equals(pubAfterBytes)) {
        return { ok: false, ...waiting('write_state_unknown', '核对期间出版记录发生变化，已停止写入，请重新核对。') };
      }
    }

    const targetLocator = managed.external_source?.locator || feature;
    const adapter = channel(root, 'archive');
    if (typeof adapter.readRemoteScope !== 'function') {
      return { ok: false, ...waiting('remote_unavailable', '目标渠道缺少远端范围只读接口，无法安全归档。') };
    }
    const liveScope = await adapter.readRemoteScope(targetLocator, values.get('--token'));
    const liveMatchesTarget = liveScope.document_sha256 === draft.document.sha256
      && managed.attachments.every(att => liveScope.attachments.some(a => a.remote_name === att.remote_name && a.sha256 === att.sha256));
    if (liveMatchesTarget) {
      const priorSame = findCrossRootConfirmedSameRemote(root, targetLocator, outputRootAbs, draft.document.sha256, managed.attachments);
      if (priorSame) {
        return {
          ok: true,
          mode: 'standalone_archive',
          reused: true,
          archive_id: priorSame.op.id,
          verified: true,
          readback: priorSame.op.composite_readback ?? liveScope,
        };
      }
    }
    const items = buildArchiveItems(outputRootAbs, localCheck.docAbs, draft.document.sha256, localCheck.checkedAttachments, liveScope);
    const opSeed = canonicalJson({
      kind: 'standalone_archive',
      locator: targetLocator,
      request_file: managed.request_file,
      document_sha256: draft.document.sha256,
      attachments: managed.attachments.map(a => ({ remote_name: a.remote_name, sha256: a.sha256 })),
      remote_sha256: liveScope.sha256 ?? null,
    });
    const opId = `standalone-${sha256Hex(opSeed).slice(0, 20)}`;

    const result = await adapter.archiveOne(
      targetLocator,
      values.get('--token'),
      { id: opId, feature: targetLocator, request_file: managed.request_file, items },
      { featureRoot: outputRootAbs, projectRoot: root },
    );
    const postScope = await adapter.readRemoteScope(targetLocator, values.get('--token'));
    const compositeReadback = buildCompositeReadback(postScope, managed.attachments, managed.attachments.length > 0);
    if (compositeReadback) persistCompositeReadback(outputRootAbs, opId, compositeReadback);
    return { ok: true, mode: 'standalone_archive', ...result, readback: compositeReadback ?? postScope };
  }

  // 3) 独立恢复分支：只还原指定归档覆盖前的远端正文，不改本地工作稿
  if (paths.source !== 'system') throw new Error('本地单不访问远端恢复');
  const { archive, before } = history;
  if (!archive || !before?.path || !/^\.backups\/cloud\/[^/\\]+\.md$/.test(before.path)) {
    throw new Error('本单无可证覆盖前备份 ' + (archiveId ?? ''));
  }
  const backup = resolveAuthorizedPath(root, [path.join(featureRoot, '.backups/cloud')], path.resolve(featureRoot, before.path));
  resolveAuthorizedPath(root, [featureRoot], backup);
  if (!fs.existsSync(backup) || sha256Hex(fs.readFileSync(backup)) !== before.sha256) {
    throw new Error('覆盖前备份缺失或摘要不符 ' + before.path);
  }
  const adapter = channel(root, 'restore');
  if (!adapter.restoreFromArchive) throw new Error('目标渠道不支持按原归档恢复，请核对接版本');
  return adapter.restoreFromArchive(feature, values.get('--token'), {
    archive,
    cancel: values.get('--cancel-conflict'),
    prior: history.all.filter(op => op.kind === 'restore'),
    featureRoot,
  });
}
