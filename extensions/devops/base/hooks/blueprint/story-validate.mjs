// 纯只读、零写盘、零子进程的 Story 末稿确定性专业校验动作。
import * as path from 'node:path';
import { readSignedFile } from '../shared/paths.mjs';
import { parseYaml } from '../shared/yaml.mjs';
import { checkStoryInMemory } from '../../skills/story/scripts/core/story-check.mjs';
import { resolveApplicableAcceptance } from '../../skills/story/scripts/core/story-acceptance.mjs';

const waiting = (reason, unlock_condition) => ({ status: 'waiting', reason, unlock_condition });
const normRel = p => String(p ?? '').replace(/\\/g, '/').replace(/^\/+/, '');
const unique = list => [...new Set(list.filter(Boolean))];
function loadSignedChapterContract(projectRoot, validationInputs) {
  const inputs = Array.isArray(validationInputs) ? validationInputs : [];
  const entry = inputs.find(it => {
    const p = normRel(typeof it === 'string' ? it : it?.path);
    return p.endsWith('/contracts/story-chapters.json') || p === 'story-chapters.json';
  });
  if (!entry) {
    return {
      error: waiting(
        'missing_chapter_contract',
        '签入的 validation_inputs 缺少同版 story-chapters.json 章节合同，未暗读工作区其他合同；请核对扩展声明后重试。',
      ),
    };
  }
  const rel = typeof entry === 'string' ? entry : entry?.path;
  const expectedSha = typeof entry === 'object' ? entry?.sha256 : null;
  const read = readSignedFile(projectRoot, rel, expectedSha);
  if (!read.ok) {
    return { error: waiting('validation_input_drift', `同版章节合同 ${rel} 不可读或摘要漂移（${read.reason}），请重核后重试。`) };
  }
  try {
    const doc = JSON.parse(read.bytes.toString('utf8').replace(/^\uFEFF/, ''));
    if (!Array.isArray(doc?.chapters) || !doc.chapters.length) {
      return { error: waiting('invalid_chapter_contract', `章节合同 ${rel} 缺少有效 chapters 定义`) };
    }
    return { rel: read.rel, doc };
  } catch (err) {
    return { error: waiting('invalid_chapter_contract', `章节合同 ${rel} 解析失败：${err.message}`) };
  }
}

function parseSourceDescriptors(projectRoot, loadedSources) {
  return loadedSources.map(src => {
    const ext = path.extname(src.rel).toLowerCase();
    if (ext !== '.yaml' && ext !== '.yml' && ext !== '.json') {
      return { rel: src.rel, sha256: src.sha256, doc: null, parseError: null };
    }
    try {
      const doc = ext === '.json'
        ? JSON.parse(src.bytes.toString('utf8').replace(/^\uFEFF/, ''))
        : parseYaml(src.bytes.toString('utf8'), { filePath: src.abs, projectRoot });
      return { rel: src.rel, sha256: src.sha256, doc, parseError: null };
    } catch (err) {
      return { rel: src.rel, sha256: src.sha256, doc: null, parseError: String(err?.message ?? err) };
    }
  });
}

export default async function validateStory(payload = {}) {
  const projectRoot = typeof payload?.project_root === 'string' && payload.project_root.trim()
    ? path.resolve(payload.project_root) : null;
  const scopeSha = typeof payload?.scope_sha256 === 'string' && payload.scope_sha256.trim()
    ? payload.scope_sha256.trim() : null;
  const docSpec = payload?.document;
  if (!projectRoot || !scopeSha || !docSpec?.path || !docSpec?.sha256) {
    return waiting('invalid_validation_input', '缺少有效的 project_root、scope_sha256 或已签正文定位，请由宿主重签后重试。');
  }

  // 严格通过已声明 validation_inputs 定位并校验同版章节合同，禁止缺失时暗读工作区其他合同
  const contractRes = loadSignedChapterContract(projectRoot, payload.validation_inputs);
  if (contractRes.error) return contractRes.error;
  const contractChapters = contractRes.doc.chapters;
  const headingCounters = Array.isArray(contractRes.doc.heading_counters) ? contractRes.doc.heading_counters : [];

  const docRead = readSignedFile(projectRoot, docSpec.path, docSpec.sha256);
  if (!docRead.ok) {
    return waiting('document_drift', `本次已签正文 ${docSpec.path} 不可读或已变化（${docRead.reason}），请核对同版实物后重试。`);
  }

  const providedFiles = new Map([[docRead.rel, docRead.bytes]]);
  const evidencePool = new Set([docRead.rel, contractRes.rel]);

  const reqFile = typeof payload.request_file === 'string' && payload.request_file.trim()
    ? readSignedFile(projectRoot, payload.request_file) : null;
  if (reqFile?.ok) evidencePool.add(reqFile.rel);

  const loadSignedList = (entries) => {
    const loaded = [];
    for (const entry of Array.isArray(entries) ? entries : []) {
      const rawRef = typeof entry === 'string' ? entry : (entry?.path ?? entry?.source ?? '');
      const rawPath = typeof rawRef === 'string' ? rawRef.split('#', 1)[0] : '';
      const expectedSha = typeof entry === 'object' ? entry?.sha256 : null;
      if (!rawPath) continue;
      const got = readSignedFile(projectRoot, rawPath, expectedSha);
      if (!got.ok) return { error: waiting('signed_input_drift', `签入校验文件 ${rawPath} 不可读或已变化（${got.reason}），请重核同版实物。`) };
      providedFiles.set(got.rel, got.bytes);
      evidencePool.add(got.rel);
      loaded.push(got);
    }
    return { loaded };
  };

  const resLoad = loadSignedList(payload.resources);
  if (resLoad.error) return resLoad.error;
  const srcLoad = loadSignedList(payload.sources);
  if (srcLoad.error) return srcLoad.error;
  const ruleLoad = loadSignedList(payload.rule_refs);
  if (ruleLoad.error) return ruleLoad.error;
  const edLoad = loadSignedList((payload.editor_sources ?? []).map(r => ({ path: r?.source?.split('#', 1)[0], sha256: r?.sha256 })));
  if (edLoad.error) return edLoad.error;
  const viewLoad = loadSignedList(payload.view_paths);
  if (viewLoad.error) return viewLoad.error;

  const baseEvidence = unique([docRead.rel, reqFile?.ok ? reqFile.rel : null]);
  const findings = [];
  const checked = ['chapters_structure', 'heading_hierarchy', 'deterministic_numbering', 'internal_anchors', 'references', 'figure_sources', 'svg_safety'];
  const evidenceRefs = new Set(baseEvidence);

  const acc = payload.acceptance ?? { kind: 'none', ids: [] };
  const accRes = resolveApplicableAcceptance({
    mode: acc.kind ?? 'none',
    boundIds: acc.ids ?? [],
    subjectId: payload.subject_id ?? null,
    basis: payload.basis ?? null,
    sources: acc.kind === 'from_sources' ? parseSourceDescriptors(projectRoot, srcLoad.loaded) : [],
    scopeItems: Array.isArray(payload.current_scope_items) ? payload.current_scope_items : null,
    partialInput: false,
  });

  const applicableIds = accRes.ids;
  const scopeReason = acc.kind === 'from_sources' ? accRes.scope_reason : null;
  if (acc.kind === 'bound' || acc.kind === 'from_sources') checked.push('acceptance_ids');
  for (const ef of accRes.evidence_files) if (evidencePool.has(ef)) evidenceRefs.add(ef);
  for (const gap of accRes.gaps) {
    const gapFiles = unique([...baseEvidence, gap.file, ...(gap.files ?? [])]).filter(p => evidencePool.has(p));
    findings.push({
      kind: 'missing_evidence',
      problem: gap.problem,
      evidence: gapFiles.length ? gapFiles : [docRead.rel],
      close_condition: gap.close_condition,
    });
  }

  const mem = checkStoryInMemory({
    storyText: docRead.bytes.toString('utf8'), storyPath: docRead.rel, files: providedFiles,
    chapters: contractChapters, headingCounters, applicableIds,
    resources: payload.resources ?? [], editorSources: payload.editor_sources ?? [], viewPaths: payload.view_paths ?? [],
    sources: payload.sources ?? [], ruleRefs: payload.rule_refs ?? [], userMessages: payload.user_messages ?? [], displayRequired: payload.display_required === true,
  });
  // 依据只能列签入的文件；没签入的目标写在问题里
  for (const f of mem.findings) {
    const evidence = f.evidence.filter(ref => evidencePool.has(ref.split('#', 1)[0]));
    findings.push({ ...f, evidence: evidence.length ? evidence : [docRead.rel] });
  }
  for (const { from, to } of mem.described.references) for (const ref of [from, to]) if (evidencePool.has(ref.split('#', 1)[0])) evidenceRefs.add(ref.split('#', 1)[0]);
  for (const res of resLoad.loaded) if (/\.svg$/i.test(res.rel)) evidenceRefs.add(res.rel);

  for (const ed of edLoad.loaded) evidenceRefs.add(ed.rel);
  for (const vw of viewLoad.loaded) evidenceRefs.add(vw.rel);
  for (const rl of ruleLoad.loaded) evidenceRefs.add(rl.rel);

  return {
    status: 'success',
    scope_sha256: scopeSha,
    validation: {
      status: findings.length ? 'findings' : 'pass',
      checked: unique(checked),
      applicable_acceptance_ids: applicableIds,
      evidence_refs: [...evidenceRefs].filter(p => evidencePool.has(p)).sort(),
      findings,
      ...(scopeReason ? { scope_reason: scopeReason } : {}),
      ...(applicableIds.length || findings.some(f => f.kind === 'missing_evidence') ? {} : {
        no_applicable_reason: acc.kind === 'none' ? '本单没有要核的正式验收编号'
          : payload.basis?.kind === 'sources' && !accRes.evidence_files.length ? '本单依据业务原件核收，签入的来源里没有正式设计，所以没有编号可核。这不说明依据已经充分' : '本单绑定或签入的设计里没有验收编号',
      }),
    },
  };
}
