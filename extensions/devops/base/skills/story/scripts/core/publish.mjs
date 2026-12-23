import { createRequire } from 'node:module';
import fs from 'node:fs';
import path from 'node:path';
import {
  extensionRoot, sha256Hex, canonicalJson, resolveAuthorizedPath,
  computeRemoteBaselineSha256, relDisplay,
} from '../../../../hooks/shared/paths.mjs';
import { resolveProjectPaths } from '../../../../hooks/shared/feature-paths.mjs';
import {
  findManagedDesignRequests, readManagedDesignRequest, readPublicPublicationStatus, resolveStoryContext, validateReviewProjection,
} from '../../../../hooks/shared/framework-access.mjs';
import { evaluateDevopsEntries } from '../../../story-adaptation/scripts/entries.mjs';
import { markdownLinks } from '../../../../hooks/shared/markdown-links.mjs';
import { validateDraftFigureSources } from './figures.mjs';

const BODY = 'AR-design.md';
const HEX64 = /^[0-9a-f]{64}$/;
const requireChannel = createRequire(import.meta.url);

class PreSendChannelError extends Error {
  constructor(reason, message) {
    super(message);
    this.preSend = true;
    this.reason = reason;
  }
}

function channel(root, name, { phase = 'pre_send' } = {}) {
  const file = resolveAuthorizedPath(root, [root], path.join(extensionRoot(root), 'devops/adapters/scripts', `${name}.js`));
  const disp = relDisplay(root, file);
  if (!fs.existsSync(file)) {
    if (phase === 'recover') {
      const e = new Error(`原写入仍待核实，但目标仓缺少渠道脚本 ${disp}；请先恢复对接环境后再核原操作，不得重发。`);
      e.reason = 'adapter_missing';
      throw e;
    }
    throw new PreSendChannelError('adapter_missing', `目标仓未配置渠道脚本 ${disp}，尚未发送任何外部请求。`);
  }
  try {
    return requireChannel(file);
  } catch (err) {
    if (phase === 'recover') {
      const e = new Error(`原写入仍待核实，但渠道脚本 ${disp} 加载失败；请先修复对接环境后再核原操作，不得重发。`);
      e.reason = 'adapter_load_failed';
      throw e;
    }
    throw new PreSendChannelError('adapter_load_failed', `渠道脚本 ${disp} 加载失败（${err?.message ?? err}），尚未发送任何外部请求。`);
  }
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

function realOrResolved(p) {
  const abs = path.resolve(p);
  return fs.existsSync(abs) ? fs.realpathSync(abs) : abs;
}

function isInsideDir(dirReal, targetReal) {
  const norm = s => (process.platform === 'win32' ? s.toLowerCase() : s);
  const rel = path.relative(norm(dirReal), norm(targetReal));
  return rel !== '' && !rel.startsWith('..') && !path.isAbsolute(rel);
}

function walkFilesRecursive(dirAbs, out = []) {
  if (!fs.existsSync(dirAbs) || !fs.statSync(dirAbs).isDirectory()) return out;
  for (const entry of fs.readdirSync(dirAbs, { withFileTypes: true }).sort((a, b) => a.name.localeCompare(b.name))) {
    if (entry.isSymbolicLink()) throw new PreSendChannelError('invalid_attachment_symlink', `交付目录不允许符号链接：${entry.name}`);
    const full = path.join(dirAbs, entry.name);
    if (entry.isDirectory()) walkFilesRecursive(full, out);
    else if (entry.isFile()) out.push(fs.realpathSync(full));
  }
  return out;
}

function collectStoryReferencedAbs(docAbs, docText) {
  const referenced = new Set();
  const docDir = path.dirname(docAbs);
  let inFence = false;
  let fenceChar = '';
  let fenceLen = 0;
  for (const line of String(docText ?? '').split(/\r?\n/)) {
    const trimmed = line.trimStart();
    const fence = /^(`{3,}|~{3,})/.exec(trimmed);
    if (fence) {
      if (!inFence) {
        inFence = true;
        fenceChar = fence[1][0];
        fenceLen = fence[1].length;
      } else if (fence[1][0] === fenceChar && fence[1].length >= fenceLen && trimmed.slice(fence[1].length).trim() === '') {
        inFence = false;
      }
      continue;
    }
    if (inFence) continue;
    for (const link of markdownLinks(line).links) {
      const target = String(link.target ?? '').trim();
      if (!target || /^[a-z][a-z0-9+.-]*:/i.test(target) || target.startsWith('#') || target.startsWith('/')) continue;
      const cleanRaw = target.split(/[?#]/, 1)[0];
      let decoded;
      try { decoded = decodeURIComponent(cleanRaw); } catch { continue; }
      if (!decoded) continue;
      const abs = path.resolve(docDir, decoded);
      referenced.add(realOrResolved(abs));
    }
  }
  return referenced;
}

function computeSelectionSha256(locator, requestFile, document, attachments) {
  const sortedAtts = (attachments ?? [])
    .map(a => ({ path: a.path, remote_name: a.remote_name, sha256: a.sha256 }))
    .sort((a, b) => (a.remote_name < b.remote_name ? -1 : a.remote_name > b.remote_name ? 1 : 0));
  return sha256Hex(canonicalJson([
    locator,
    requestFile,
    { path: document.path, sha256: document.sha256 },
    sortedAtts,
  ]));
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
    const expectedWrittenSha = item.expected_remote_body_sha256 ?? item.local_sha256;
    if (op.kind !== 'archive' || item.mode === 'verify_readback' || !item.before?.path
      || !HEX64.test(String(original ?? '')) || original === expectedWrittenSha
      || expectedWrittenSha !== observed(op).sha256) return false;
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
      const expDoc = op.items?.[BODY]?.expected_remote_body_sha256 ?? docSha;
      if (op.items?.[BODY]?.local_sha256 !== docSha || op.items?.[BODY]?.readback?.sha256 !== expDoc) continue;
      const cr = op.composite_readback;
      if (cr?.document?.sha256 === expDoc && Array.isArray(cr.attachments)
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

function findExpectedStandaloneBaseline(root, locator, primaryRoot, managed) {
  let latestOp = null;
  let latestStamp = -1;
  for (const dir of relatedOutputRoots(root, locator, primaryRoot)) {
    let h;
    try { h = readPublishHistory(dir, { feature: locator }); } catch { continue; }
    const last = h.last_confirmed;
    if (!last) continue;
    const rb = last.items?.[BODY]?.readback;
    const stamp = Date.parse(rb?.at ?? last.completed_at) || 0;
    if (!latestOp || stamp >= latestStamp) {
      latestOp = last;
      latestStamp = stamp;
    }
  }
  if (latestOp) {
    const cr = latestOp.composite_readback;
    if (cr?.revision && HEX64.test(String(cr.sha256 ?? ''))) {
      return { revision: cr.revision, sha256: cr.sha256, source: 'publish_history' };
    }
    const bodyRb = latestOp.items?.[BODY]?.readback;
    if (bodyRb?.revision && HEX64.test(String(bodyRb.sha256 ?? ''))) {
      const attList = Object.entries(latestOp.items)
        .filter(([k, it]) => k !== BODY && HEX64.test(String(it?.readback?.sha256 ?? '')))
        .map(([k, it]) => ({ remote_name: it.remote_path ?? k, sha256: it.readback.sha256 }));
      const comp = computeRemoteBaselineSha256(bodyRb.sha256, attList);
      if (comp) return { revision: bodyRb.revision, sha256: comp, source: 'publish_history' };
    }
  }
  const reqBase = managed?.external_source?.remote_baseline;
  if (reqBase && typeof reqBase.revision === 'string' && reqBase.revision.trim() && HEX64.test(String(reqBase.sha256 ?? ''))) {
    return { revision: reqBase.revision.trim(), sha256: reqBase.sha256, source: 'request_baseline' };
  }
  return null;
}

export async function publicationStatus(paths, values = null) {
  const explicitRequest = values?.get('--request-file') || null;
  const history = readPublishHistory(paths.featureRoot, { feature: paths.feature });
  const story = fs.existsSync(paths.storyPath) ? sha256Hex(fs.readFileSync(paths.storyPath)) : null;
  const remote = history.last_confirmed?.items[BODY]?.readback?.sha256;
  const out = {
    ...history,
    output_root: paths.featureRel,
    story_path: relDisplay(paths.root, paths.storyPath),
    story_sha256: story,
    matches_readback: Boolean(story && remote === story),
  };

  let remoteVersion = null;
  if (paths.source === 'system') {
    try {
      const adapter = channel(paths.root, 'archive');
      if (typeof adapter.readRemoteScope === 'function') {
        const live = await adapter.readRemoteScope(paths.feature, undefined);
        if (live) remoteVersion = { revision: live.revision, sha256: live.sha256, document_sha256: live.document_sha256 };
      }
    } catch {}
  }
  if (remoteVersion) out.remote_version = remoteVersion;

  if (hasFramework(paths.root)) {
    try {
      const rows = findManagedDesignRequests(paths.root, {
        feature: paths.source === 'system' ? null : paths.feature,
        locator: paths.source === 'system' ? paths.feature : null,
        requestFile: explicitRequest,
        includeMismatched: Boolean(explicitRequest),
      });
      out.candidates = rows.map(row => {
        const bpId = row.subject_id || row.locator || paths.feature;
        try {
          const detail = readManagedDesignRequest(paths.root, { blueprintId: bpId, requestFile: row.request_file });
          const doc = detail.publication_doc?.draft?.document ?? null;
          const loc = row.locator || paths.feature;
          const outRootAbs = detail.output_root ? path.resolve(paths.root, detail.output_root) : paths.featureRoot;
          const selectionSha = doc?.path && HEX64.test(String(doc.sha256 ?? ''))
            ? computeSelectionSha256(loc, detail.request_file, doc, detail.attachments)
            : null;
          const baseline = findExpectedStandaloneBaseline(paths.root, loc, outRootAbs, detail);
          const pubQuery = (explicitRequest || rows.length === 1)
            ? readPublicPublicationStatus(paths.root, { requestFile: detail.request_file, blueprintId: row.subject_id ?? null })
            : null;
          return {
            request_file: detail.request_file,
            subject_id: row.subject_id,
            locator: row.locator,
            target_matches: row.target_matches,
            output_root: detail.output_root,
            document: doc,
            attachments: detail.attachments,
            selection_sha256: selectionSha,
            baseline,
            review_required: pubQuery
              ? (pubQuery.ok ? pubQuery.publication.review.required : null)
              : (detail.publication?.review_required ?? null),
            review_current: pubQuery ? (pubQuery.ok ? pubQuery.publication.review.current : false) : null,
            review_verdict: pubQuery ? (pubQuery.ok ? pubQuery.publication.review.verdict : null) : (detail.publication_doc?.review?.verdict?.status ?? null),
            publication_complete: pubQuery ? (pubQuery.ok ? pubQuery.publication.complete : false) : (detail.completion?.complete ?? null),
            ...(pubQuery && !pubQuery.ok ? { publication_status_error: pubQuery.error } : {}),
            ...(detail.reference_evidence_error ? { reference_evidence_error: detail.reference_evidence_error } : {}),
            bindings_ready: detail.publication?.bindings_ready ?? null,
            mode: detail.publication?.mode ?? null,
            completion: detail.completion,
            archive_pending: detail.archive_pending,
          };
        } catch (e) {
          return { request_file: row.request_file, subject_id: bpId, locator: row.locator, target_matches: row.target_matches, error: String(e?.message ?? e) };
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

function checkLocalArtifacts(root, featureRoot, document, attachments, basis, options = {}) {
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
  const figCheck = validateDraftFigureSources(featureRoot, docText, options.editorSources ?? []);
  if (!figCheck.ok) {
    return { ok: false, reason: 'invalid_figure_sources', message: `正式图源与编辑关系校验失败：${figCheck.problems.join('；')}` };
  }
  const referencedAbsSet = collectStoryReferencedAbs(docAbs, docText);
  const dedicatedDir = realOrResolved(path.join(featureRoot, 'AR', 'attachments'));
  const publishFiguresDir = realOrResolved(path.join(featureRoot, 'AR', 'figures', 'publish'));
  const localFiguresDir = realOrResolved(path.join(featureRoot, 'AR', 'figures', 'local'));
  const authorizedNames = new Set();
  const authorizedAttachmentReal = new Set();
  const checkedAttachments = [];
  const referencedAttachments = [];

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
    const attReal = fs.realpathSync(abs);
    if (isInsideDir(localFiguresDir, attReal)) {
      return { ok: false, reason: 'local_figure_disallowed', message: `仅本地查看图 ${att.path} 不得作为远端附件上传` };
    }
    const actualSha = sha256Hex(fs.readFileSync(attReal));
    if (actualSha !== att.sha256) {
      return { ok: false, reason: 'attachment_changed', message: `应传附件字节与本次授权摘要不符：${att.path}` };
    }
    const isReferenced = referencedAbsSet.has(attReal);
    if (att.remote_name === 'design-review.md') {
      if (basis?.design?.review_sha256) {
        if (actualSha !== basis.design.review_sha256) {
          return { ok: false, reason: 'design_review_mismatch', message: '设计评审附件摘要与当前正式设计 review_sha256 不一致' };
        }
      } else if (options.subjectId && hasFramework(root)) {
        const proj = validateReviewProjection(root, options.subjectId);
        if (!proj.ok || proj.sha256 !== actualSha) {
          return {
            ok: false,
            reason: 'design_review_mismatch',
            message: `设计评审附件与蓝图评审投影核验不符（${proj.issues.join('；') || '摘要不一致'}）`,
          };
        }
      } else {
        return { ok: false, reason: 'design_review_mismatch', message: '缺少正式设计评审依据，不能上传 design-review.md' };
      }
    } else if (!isReferenced) {
      return {
        ok: false,
        reason: 'unapproved_attachment',
        message: `附件 ${att.path}（${att.remote_name}）未被当前正文引用；当前原生请求合同尚无非正文点名副本的授权载体（需上游提供带身份与用途声明的正式授权字段），保留现状且未自动上传`,
      };
    }
    authorizedAttachmentReal.add(attReal);
    checkedAttachments.push({ ...att, abs: attReal, referenced: isReferenced });
    if (isReferenced) referencedAttachments.push({ remote_name: att.remote_name, sha256: actualSha });
  }

  // 递归核对 AR/attachments/ 与 AR/figures/publish/：存在不在本次授权集合中的旧件/未获准件时拒绝照单全传，不删原件
  const extras = [];
  for (const scanDir of [dedicatedDir, publishFiguresDir]) {
    if (!fs.existsSync(scanDir) || !fs.statSync(scanDir).isDirectory()) continue;
    for (const fileReal of walkFilesRecursive(scanDir)) {
      if (!authorizedAttachmentReal.has(fileReal)) {
        extras.push(relDisplay(featureRoot, fileReal));
      }
    }
  }
  if (extras.length) {
    return {
      ok: false,
      reason: 'unapproved_attachment',
      message: `交付目录含未在本次授权范围的文件（${extras.join('、')}），请核对并清理或明确授权后重试`,
    };
  }
  return { ok: true, docAbs, checkedAttachments, referencedAttachments };
}

function buildCompositeReadback(rawReadback, expectedDocSha, expectedAttachments, needsRefEvidence) {
  if (!rawReadback || typeof rawReadback.revision !== 'string' || !rawReadback.revision.trim()) return null;
  const docSha = rawReadback.document?.sha256 ?? rawReadback.document_sha256 ?? null;
  if (!HEX64.test(String(docSha ?? '')) || (expectedDocSha && docSha !== expectedDocSha)) return null;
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
  if (!compositeSha) return null;
  const refEvidence = typeof rawReadback.reference_evidence === 'string' && rawReadback.reference_evidence.trim()
    ? rawReadback.reference_evidence.trim()
    : null;
  if (needsRefEvidence && !refEvidence) return null;
  return {
    revision: rawReadback.revision,
    sha256: compositeSha,
    document: { sha256: docSha },
    attachments: normalized,
    ...(refEvidence ? { reference_evidence: refEvidence } : {}),
  };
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

/** 受管与独立入口共用的远端基线核对、条件写入与组合读回核心。 */
async function executeChannelArchive({
  root,
  featureRoot,
  locator,
  adapter,
  documentSha,
  attachments,
  checkedAttachments,
  referencedAttachments,
  docAbs,
  needsRefEvidence,
  expectedBaseline,
  confirmRemote = null,
  operationMeta,
  onPreWriteConflict = null,
}) {
  if (typeof adapter.readRemoteScope !== 'function') {
    return { ok: false, preSend: true, reason: 'remote_unavailable', message: '目标渠道缺少远端范围只读接口，尚未发送。' };
  }
  let liveScope;
  try {
    liveScope = await adapter.readRemoteScope(locator, undefined, { expectedReferences: referencedAttachments });
  } catch (e) {
    if (onPreWriteConflict) onPreWriteConflict();
    return { ok: false, preSend: true, reason: 'remote_unavailable', message: `无法读取远端当前正文与受管附件范围（${e?.message ?? e}），保留现状，未发送。` };
  }

  const localBodyText = fs.readFileSync(docAbs, 'utf8');
  const preparedRemote = typeof adapter.prepareRemoteDocument === 'function'
    ? adapter.prepareRemoteDocument(localBodyText, checkedAttachments)
    : { body: localBodyText, sha256: documentSha, transformed: false };
  const expectedRemoteDocSha = preparedRemote.sha256;

  const sameAsTarget = liveScope.document_sha256 === expectedRemoteDocSha
    && attachments.every(att => liveScope.attachments.some(a => a.remote_name === att.remote_name && a.sha256 === att.sha256));

  if (sameAsTarget) {
    const priorSame = findCrossRootConfirmedSameRemote(root, locator, featureRoot, expectedRemoteDocSha, attachments)
      ?? findCrossRootConfirmedSameRemote(root, locator, featureRoot, documentSha, attachments);
    if (priorSame) {
      const reusedReadback = buildCompositeReadback(
        priorSame.op.composite_readback ?? liveScope,
        expectedRemoteDocSha,
        attachments,
        needsRefEvidence,
      );
      if (reusedReadback) {
        return {
          ok: true,
          reused: true,
          archive_id: priorSame.op.id,
          expectedRemoteDocSha,
          compositeReadback: reusedReadback,
        };
      }
    }
  }

  const remoteIsEmpty = liveScope.document_sha256 === null && liveScope.attachments.length === 0;
  let baselineOk = false;
  if (confirmRemote) {
    // 用户明确确认某个远端版本时，必须严格匹配该组 revision 与 sha256，不回退到旧基线放行
    baselineOk = confirmRemote.revision === liveScope.revision && confirmRemote.sha256 === liveScope.sha256;
  } else if (expectedBaseline) {
    baselineOk = liveScope.sha256 === expectedBaseline.sha256;
  } else {
    baselineOk = remoteIsEmpty;
  }

  if (!baselineOk && !sameAsTarget) {
    if (onPreWriteConflict) onPreWriteConflict();
    return {
      ok: false,
      preSend: true,
      reason: 'version_conflict',
      message: confirmRemote
        ? '远端当前版本与你确认的 --confirm-remote 不一致，已停写保护，请重新核对远端版本。'
        : (expectedBaseline
          ? '远端受管范围自取材或上次确认后已变化，请核对当前远端版本并取得覆盖确认后再继续。'
          : '缺少可证远端覆盖基线且远端当前非空，请先通过 --status 核对当前远端版本并以 --confirm-remote 明确确认。'),
      remote_version: { revision: liveScope.revision, sha256: liveScope.sha256 },
    };
  }

  const items = buildArchiveItems(featureRoot, docAbs, documentSha, checkedAttachments, liveScope);
  const operation = {
    ...operationMeta,
    feature: locator,
    expected_references: referencedAttachments,
    items,
  };
  const result = await adapter.archiveOne(locator, undefined, operation, { featureRoot, projectRoot: root });
  const postScope = await adapter.readRemoteScope(locator, undefined, { expectedReferences: referencedAttachments });
  const compositeReadback = buildCompositeReadback(postScope, expectedRemoteDocSha, attachments, needsRefEvidence);
  if (!compositeReadback) {
    return {
      ok: false,
      preSend: false,
      reason: 'readback_incomplete',
      message: postScope?.reference_gaps?.length
        ? `写入后远端引用核验未通过（${postScope.reference_gaps.join('；')}），已保留逐件记录，不宣布整体成功。`
        : '写入后远端组合读回或必要引用证据不完整，已保留逐件记录，不宣布整体成功。',
      result,
    };
  }
  return { ok: true, reused: false, archive_id: operation.id, result, expectedRemoteDocSha, compositeReadback };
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
  const shapeErr = validatePayloadShape(payload);
  if (shapeErr) {
    return waiting('invalid_payload', `归档载荷不合法（${shapeErr}），尚未发送。`);
  }
  const computedOpId = sha256Hex(canonicalJson(payload));
  if (operation_id && operation_id !== computedOpId) {
    return waiting('operation_id_mismatch', '归档载荷与 operation_id 不一致，尚未发送。');
  }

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

  // 1) 已有同操作发送记录：优先核查/恢复，不重发、不覆盖备份；适配器不可用时绝不误报未发送
  if (sent.length) {
    if (sent.length !== 1) return unknown();
    let op = sent[0];
    let adapter;
    try {
      adapter = channel(root, 'archive', { phase: 'recover' });
    } catch (err) {
      if (['adapter_missing', 'adapter_load_failed'].includes(err?.reason)) {
        return waiting(
          err.reason,
          '恢复通道当前不可用（目标环境渠道适配器缺失或加载失败）；请先修复目标环境适配器，再按原操作核对远端原件，严禁重发写入。',
        );
      }
      throw err;
    }
    if (history.pending.includes(op)) {
      if (!adapter.recoverOne || !op.items?.[BODY]?.local_sha256) return unknown();
      await adapter.recoverOne(locator, undefined, 'archive', op.id, { featureRoot: feature });
      op = readPublishHistory(feature, { feature: locator }).all.find(row => row.kind === 'archive' && row.id === op.id);
    }
    const expectedDocSha = op?.items?.[BODY]?.expected_remote_body_sha256 ?? document.sha256;
    if (!op || Object.entries(op.items).some(([k, it]) => {
      const exp = k === BODY ? expectedDocSha : it.local_sha256;
      return !it.readback || (exp && it.readback.sha256 !== exp);
    })) {
      return unknown();
    }
    const bodyReadback = op.items[BODY]?.readback;
    if (!bodyReadback?.revision?.trim() || bodyReadback.sha256 !== expectedDocSha) return unknown();

    let needsRef = attachments.length > 0;
    if (hasFramework(root)) {
      try {
        const m = readManagedDesignRequest(root, { blueprintId: subject_id, requestFile: request_file });
        if (m.requires_reference_evidence === null || m.reference_evidence_error) return unknown();
        needsRef = Boolean(m.requires_reference_evidence);
      } catch {}
    }

    let rawComposite = op.composite_readback ?? null;
    if (!rawComposite && typeof adapter.readRemoteScope === 'function') {
      try {
        const expectedRefs = Array.isArray(op.expected_references)
          ? op.expected_references
          : attachments.map(a => ({ remote_name: a.remote_name, sha256: a.sha256 }));
        const live = await adapter.readRemoteScope(locator, undefined, { expectedReferences: expectedRefs });
        if (live?.document_sha256 === expectedDocSha) rawComposite = live;
      } catch {}
    }
    const compositeReadback = buildCompositeReadback(rawComposite, expectedDocSha, attachments, needsRef);
    if (!compositeReadback) return unknown();
    const actual = {
      operation_id: computedOpId,
      payload,
      expected_document_sha256: expectedDocSha,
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

  let adapter;
  try {
    adapter = channel(root, 'archive');
  } catch (err) {
    if (err?.preSend === true) {
      return waiting(err.reason || 'adapter_missing', err.message);
    }
    throw err;
  }
  const recordUnsent = () => {
    if (matched.length || !adapter.recordNotWritten) return;
    resolveAuthorizedPath(root, [feature], path.join(feature, 'AR', 'story-src', 'publish-history'));
    adapter.recordNotWritten(feature, payload, locator);
  };

  // 4) 受管新写前先核同一安装实际启用的企业规则、写作、独审和归档动作
  let managed;
  if (hasFramework(root)) {
    const entries = evaluateDevopsEntries(root, null, { purpose: 'archive' });
    const policyRow = entries.selected_bindings.find(b => b.id === 'story-policy');
    if (!policyRow || !policyRow.selected || !policyRow.scheduled) {
      recordUnsent();
      return waiting('policy_required', '当前安装尚未启用企业独审成文规则（story-policy），受管归档未开放，保留原件，未发送。');
    }
    if (!['ready', 'not_adapted'].includes(entries.status) || entries.problems.length > 0) {
      recordUnsent();
      return waiting('binding_unavailable', `本单归档所需安装绑定未就位（${entries.status}），保留原件，未发送。`);
    }

    try {
      managed = readManagedDesignRequest(root, { blueprintId: subject_id, requestFile: request_file });
    } catch {
      recordUnsent();
      return waiting('review_required', '无法读取本单原生请求与同版独立审读记录，保留原件，未发送。');
    }
    const pubQuery = readPublicPublicationStatus(root, { requestFile: request_file, blueprintId: subject_id || null, fresh: true });
    if (!pubQuery.ok) {
      recordUnsent();
      return waiting('publication_status_failed', `宿主公开出版状态查询未通过（${pubQuery.error}），保留原件，未发送。`);
    }
    const draft = managed.publication_doc?.draft;
    const reviewOk = Boolean(
      !managed.stale
      && !managed.origin_gap
      && managed.publication?.bindings_ready === true
      && pubQuery.publication.review.required === true
      && pubQuery.publication.review.current === true
      && draft?.document?.sha256 === document.sha256
      && canonicalJson(managed.attachments) === canonicalJson(attachments),
    );
    if (!reviewOk) {
      recordUnsent();
      return waiting('review_required', pubQuery.publication.review.reason || '当前稿件或附件尚未取得同版原生独立审读通过结论，保留原件，未发送。');
    }
    if (managed.requires_reference_evidence === null || managed.reference_evidence_error) {
      recordUnsent();
      return waiting('reference_evidence_unverified', `归档前正文或引用证据义务核查失败（${managed.reference_evidence_error ?? '引用证据状态未知'}），保留原件，未发送。`);
    }
  } else {
    recordUnsent();
    return waiting('review_required', '缺少受管宿主环境，无法核验同版原生独立审读，未发送。');
  }

  // 5) 核实际正文与附件字节、用途及交付目录无未获准旧件
  const localCheck = checkLocalArtifacts(root, feature, document, attachments, basis, {
    subjectId: subject_id,
    editorSources: managed?.publication_doc?.draft?.editor_sources ?? [],
  });
  if (!localCheck.ok) {
    recordUnsent();
    return waiting(localCheck.reason, `${localCheck.message}。保留现状，未发送。`);
  }

  // 6) 共用渠道基线核对、条件写与组合读回
  const needsRefEvidence = Boolean(managed.requires_reference_evidence || localCheck.referencedAttachments.length > 0);
  const channelOpId = `op-${computedOpId.slice(0, 24)}`;
  const exec = await executeChannelArchive({
    root,
    featureRoot: feature,
    locator,
    adapter,
    documentSha: document.sha256,
    attachments,
    checkedAttachments: localCheck.checkedAttachments,
    referencedAttachments: localCheck.referencedAttachments,
    docAbs: localCheck.docAbs,
    needsRefEvidence,
    expectedBaseline: baseline,
    operationMeta: { id: channelOpId, operation_id: computedOpId, payload },
    onPreWriteConflict: recordUnsent,
  });
  if (!exec.ok) {
    if (exec.preSend) {
      return waiting(exec.reason, exec.message, exec.remote_version ? { remote_version: exec.remote_version } : {});
    }
    return unknown();
  }
  const actual = {
    operation_id: computedOpId,
    payload,
    expected_document_sha256: exec.expectedRemoteDocSha ?? document.sha256,
    readback: exec.compositeReadback,
  };
  if (!writeOrVerifyReceipt(receipt, actual)) return unknown();
  return { status: 'success', receipt: receipt_path };
}

function parseConfirmRemote(raw) {
  if (!raw) return null;
  let parsed;
  try {
    parsed = JSON.parse(String(raw));
  } catch (e) {
    throw new Error(`--confirm-remote 须为合法 JSON 对象 {"revision": "...", "sha256": "..."}（${e?.message ?? e}）`);
  }
  if (!parsed || typeof parsed !== 'object' || typeof parsed.revision !== 'string' || !parsed.revision.trim() || !HEX64.test(String(parsed.sha256 ?? ''))) {
    throw new Error('--confirm-remote 缺少有效的 revision 或 64 位 sha256');
  }
  return { revision: parsed.revision.trim(), sha256: parsed.sha256 };
}

function findRestorableArchiveAcrossRoots(root, locator, primaryRoot, archiveId, explicitRootOnly = false) {
  const rootsToSearch = explicitRootOnly ? [path.resolve(primaryRoot)] : relatedOutputRoots(root, locator, primaryRoot);
  const matches = [];
  for (const dir of rootsToSearch) {
    let h;
    try { h = readPublishHistory(dir, { feature: locator, archive_id: archiveId }); } catch { continue; }
    if (h.archive && h.before) {
      matches.push({ root: dir, history: h, archive: h.archive, before: h.before });
    }
  }
  return matches;
}

export async function publish(paths, flags, values) {
  const { root, feature, featureRoot } = paths;
  resolveAuthorizedPath(root, [root], featureRoot);
  const archiveId = values.get('--archive-id');
  const explicitRequest = values.get('--request-file') || null;
  if (flags.has('--archive') === flags.has('--restore')) throw new Error('归档与恢复须按本次委托单独执行');

  // 1) 待核操作检查（覆盖关联输出根）：逐件区分已证、待核与尚未发，并经同一组合读回核实整单，不授予重发权
  const crossPending = findCrossRootPending(root, feature, featureRoot);
  if (crossPending.length) {
    const first = crossPending[0];
    const op = first.op;
    if (crossPending.length !== 1 || op.corrupt || op.payload || (op.kind === 'archive') !== flags.has('--archive')
      || (archiveId && (op.kind === 'archive' ? op.id : op.archive_id) !== archiveId) || paths.source !== 'system') {
      return { ok: false, status: 'write_state_unknown', reason: '原操作须由原调用核实，未重传' };
    }
    const partitionItems = (itemsObj = {}) => {
      const confirmed = [], pending = [], unsent = [];
      for (const [k, row] of Object.entries(itemsObj)) {
        if (row?.readback) confirmed.push(k);
        else if (row?.pending || row?.written_at) pending.push(k);
        else unsent.push(k);
      }
      return { confirmed, pending, unsent };
    };
    try {
      let adapter;
    try {
      adapter = channel(root, 'archive', { phase: 'recover' });
    } catch (err) {
      if (['adapter_missing', 'adapter_load_failed'].includes(err?.reason)) {
        return waiting(
          err.reason,
          '恢复通道当前不可用（目标环境渠道适配器缺失或加载失败）；请先修复目标环境适配器，再按原操作核对远端原件，严禁重发写入。',
        );
      }
      throw err;
    }
      const rec = await adapter.recoverOne(feature, undefined, op.kind, op.id, { featureRoot: first.root });
      if (op.kind !== 'archive') return rec;
      const afterOp = readPublishHistory(first.root, { feature }).all.find(row => row.kind === 'archive' && row.id === op.id);
      const split = partitionItems(afterOp?.items ?? {});
      if (split.pending.length || split.unsent.length || typeof adapter.readRemoteScope !== 'function') {
        return {
          ok: false,
          status: 'write_state_unknown',
          reason: '多件归档仅完成部分读回，保留已证项与现场，不自动补发',
          ...split,
        };
      }
      const expectedDocSha = afterOp.items?.[BODY]?.expected_remote_body_sha256 ?? afterOp.items?.[BODY]?.local_sha256;
      const expectedAtts = Object.entries(afterOp.items ?? {})
        .filter(([k]) => k !== BODY)
        .map(([, row]) => ({ remote_name: row.remote_path, sha256: row.local_sha256 }));
      const expectedRefs = Array.isArray(afterOp.expected_references) ? afterOp.expected_references : expectedAtts;
      const liveScope = await adapter.readRemoteScope(feature, undefined, { expectedReferences: expectedRefs });
      const composite = buildCompositeReadback(liveScope, expectedDocSha, expectedAtts, expectedRefs.length > 0);
      if (!composite) {
        return {
          ok: false,
          status: 'write_state_unknown',
          reason: '逐件核回后整单组合读回或引用证据仍不完整，保留已证项，不宣布整单成功',
          ...split,
        };
      }
      return { ok: true, ...rec, verified: true, readback: composite, ...split };
    } catch (error) {
      const latest = readPublishHistory(first.root, { feature }).all.find(row => row.kind === op.kind && row.id === op.id);
      const split = partitionItems(latest?.items ?? op.items ?? {});
      return { ok: false, status: 'write_state_unknown', reason: error.message, ...split };
    }
  }

  // 2) 独立归档分支：按外部授权核同单、核本地交付集、核远端基线并走同一渠道核心，零新增作者/审读调用
  if (flags.has('--archive')) {
    if (paths.source !== 'system') {
      return { ok: false, ...waiting('invalid_external_locator', `仅外部单（AR 开头）可归档到需求系统，当前收到 ${feature}，未发送。`) };
    }
    const ctx = resolveStoryContext(root, { locator: feature, requestFile: explicitRequest, requireExternalLocator: true });
    if (!ctx.ok) {
      const reason = (!explicitRequest && ctx.reason === 'request_not_found') ? 'review_required' : ctx.reason;
      return {
        ok: false,
        ...waiting(reason, ctx.message, ctx.candidates ? { candidates: ctx.candidates } : {}),
      };
    }

    let managed = ctx.detail;
    if (managed.stale) managed = readManagedDesignRequest(root, { blueprintId: ctx.subject_id || feature, requestFile: ctx.row.request_file });
    if (managed.stale) {
      return { ok: false, ...waiting('write_state_unknown', '读取期间出版记录发生变化，请重新核对后再归档。') };
    }
    if (managed.origin_gap) {
      return { ok: false, ...waiting('origin_gap', `原请求依据存在缺口（${managed.origin_gap}），保留现场，未发送。`) };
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
    const pubQuery = readPublicPublicationStatus(root, { requestFile: managed.request_file, blueprintId: ctx.subject_id || null, fresh: true });
    if (!pubQuery.ok) {
      return { ok: false, ...waiting('publication_status_failed', `宿主公开出版状态查询未通过（${pubQuery.error}），保留现场，未发送。`) };
    }
    if (!pub?.bindings_ready || pubQuery.publication.review.required !== true) {
      return { ok: false, ...waiting('review_required', '当前本单未落实有效独立审读义务（review_required 不成立），保留现场，未发送。') };
    }
    if (pubQuery.publication.review.current !== true || pubQuery.publication.complete !== true || !['local', 'archived'].includes(comp?.result?.status)) {
      return {
        ok: false,
        ...waiting('review_required', pubQuery.publication.review.reason || pubQuery.publication.reason || '当前稿件尚未通过同版原生独立审读或已换版未审，保留现场，未发送。'),
      };
    }
    if (managed.requires_reference_evidence === null || managed.reference_evidence_error) {
      return { ok: false, ...waiting('reference_evidence_unverified', `归档前正文或引用证据义务核查失败（${managed.reference_evidence_error ?? '引用证据状态未知'}），保留现场，未发送。`) };
    }
    if (!draft?.document?.path || !HEX64.test(String(draft.document.sha256 ?? ''))) {
      return { ok: false, ...waiting('document_missing', '出版记录缺少已核正文路径与摘要，保留现场，未发送。') };
    }

    const targetLocator = managed.external_source?.locator;
    if (!targetLocator || targetLocator !== feature) {
      return {
        ok: false,
        ...waiting('request_target_mismatch', `原请求 ${managed.request_file} 的外部单号（${targetLocator ?? '无'}）与本次授权目标 ${feature} 不符，保留现场，未发送。`),
      };
    }

    const wantedSha = values.get('--sha256') || null;
    if (wantedSha && wantedSha !== draft.document.sha256) {
      return { ok: false, ...waiting('document_changed', '指定的 --sha256 与当前已审正文摘要不一致，保留现场，未发送。') };
    }
    const selectionSha = computeSelectionSha256(targetLocator, managed.request_file, draft.document, managed.attachments);
    const wantedSelectionSha = values.get('--selection-sha256') || null;
    if (wantedSha && !wantedSelectionSha && managed.attachments.length > 0) {
      return {
        ok: false,
        ...waiting('selection_required', '本单包含受管附件，仅指定 --sha256 不能固定附件集合；请先用 --status 取得 selection_sha256 并以 --selection-sha256 确认。', {
          selection_sha256: selectionSha,
        }),
      };
    }
    if (wantedSelectionSha && wantedSelectionSha !== selectionSha) {
      return { ok: false, ...waiting('selection_mismatch', '指定的 --selection-sha256 与当前已审正文及附件集合不一致，请重新通过 --status 核对。') };
    }

    const outputRootRel = managed.output_root ?? paths.featureRel;
    const outputRootAbs = resolveAuthorizedPath(root, [root], path.resolve(root, outputRootRel));
    const pubFileAbs = managed.publication_file ? path.resolve(root, managed.publication_file) : null;
    const pubBeforeBytes = pubFileAbs && fs.existsSync(pubFileAbs) ? fs.readFileSync(pubFileAbs) : null;

    const localCheck = checkLocalArtifacts(
      root,
      outputRootAbs,
      draft.document,
      managed.attachments,
      managed.publication_doc?.basis ?? null,
      {
        subjectId: ctx.subject_id || null,
        editorSources: draft.editor_sources ?? [],
      },
    );
    if (!localCheck.ok) {
      return { ok: false, ...waiting(localCheck.reason, `${localCheck.message}。保留现场，未发送。`) };
    }
    if (pubFileAbs && pubBeforeBytes) {
      const pubAfterBytes = fs.existsSync(pubFileAbs) ? fs.readFileSync(pubFileAbs) : null;
      if (!pubAfterBytes || !pubBeforeBytes.equals(pubAfterBytes)) {
        return { ok: false, ...waiting('write_state_unknown', '核对期间出版记录发生变化，已停止写入，请重新核对。') };
      }
    }

    let adapter;
    try {
      adapter = channel(root, 'archive');
    } catch (err) {
      if (err?.preSend === true) return { ok: false, ...waiting(err.reason || 'adapter_missing', err.message) };
      throw err;
    }

    const expectedBaseline = findExpectedStandaloneBaseline(root, targetLocator, outputRootAbs, managed);
    const confirmRemote = parseConfirmRemote(values.get('--confirm-remote'));
    const needsRefEvidence = Boolean(managed.requires_reference_evidence || localCheck.referencedAttachments.length > 0);
    const opSeed = canonicalJson({
      kind: 'standalone_archive',
      locator: targetLocator,
      request_file: managed.request_file,
      selection_sha256: selectionSha,
      baseline_sha256: confirmRemote?.sha256 ?? expectedBaseline?.sha256 ?? null,
    });
    const opId = `standalone-${sha256Hex(opSeed).slice(0, 20)}`;

    const exec = await executeChannelArchive({
      root,
      featureRoot: outputRootAbs,
      locator: targetLocator,
      adapter,
      documentSha: draft.document.sha256,
      attachments: managed.attachments,
      checkedAttachments: localCheck.checkedAttachments,
      referencedAttachments: localCheck.referencedAttachments,
      docAbs: localCheck.docAbs,
      needsRefEvidence,
      expectedBaseline,
      confirmRemote,
      operationMeta: { id: opId, request_file: managed.request_file },
    });
    if (!exec.ok) {
      return {
        ok: false,
        ...waiting(exec.reason, exec.message, {
          ...(exec.remote_version ? { remote_version: exec.remote_version } : {}),
          ...(expectedBaseline ? { expected_baseline: expectedBaseline } : {}),
        }),
      };
    }
    if (exec.reused) {
      return {
        ok: true,
        mode: 'standalone_archive',
        reused: true,
        archive_id: exec.archive_id,
        verified: true,
        selection_sha256: selectionSha,
        readback: exec.compositeReadback,
      };
    }
    return {
      ok: true,
      mode: 'standalone_archive',
      ...exec.result,
      selection_sha256: selectionSha,
      readback: exec.compositeReadback,
    };
  }

  // 3) 独立恢复分支：按原操作所属业务根查找覆盖前备份并还原远端正文，不要求本地正文仍在且不改本地稿
  if (paths.source !== 'system') throw new Error('本地单不访问远端恢复');
  const matches = findRestorableArchiveAcrossRoots(root, feature, featureRoot, archiveId, Boolean(explicitRequest));
  if (!matches.length) {
    throw new Error('本单无可证覆盖前备份 ' + (archiveId ?? ''));
  }
  if (matches.length > 1 && !archiveId) {
    return {
      ok: false,
      ...waiting('ambiguous_restore_root', '多个输出根均存在可恢复归档，请通过 --archive-id 或 --request-file 明确指定。', {
        candidates: matches.map(m => ({ output_root: relDisplay(root, m.root), archive_id: m.archive.id, before_sha256: m.before.sha256 })),
      }),
    };
  }
  const chosen = matches[0];
  const { root: archiveRoot, history, archive, before } = chosen;
  if (!before?.path || !/^\.backups\/cloud\/[^/\\]+\.md$/.test(before.path)) {
    throw new Error('本单无可证覆盖前备份 ' + (archiveId ?? ''));
  }
  const backup = resolveAuthorizedPath(root, [path.join(archiveRoot, '.backups/cloud')], path.resolve(archiveRoot, before.path));
  resolveAuthorizedPath(root, [archiveRoot], backup);
  if (!fs.existsSync(backup) || sha256Hex(fs.readFileSync(backup)) !== before.sha256) {
    throw new Error('覆盖前备份缺失或摘要不符 ' + before.path);
  }
  const adapter = channel(root, 'restore');
  if (!adapter.restoreFromArchive) throw new Error('目标渠道不支持按原归档恢复，请核对接版本');
  return adapter.restoreFromArchive(feature, undefined, {
    archive,
    cancel: values.get('--cancel-conflict'),
    prior: history.all.filter(op => op.kind === 'restore'),
    featureRoot: archiveRoot,
  });
}
