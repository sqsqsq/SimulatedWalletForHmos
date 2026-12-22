// story.validate@1 — 纯只读、零写盘、零子进程的 Story 末稿确定性专业校验动作。
import * as fs from 'node:fs';
import * as path from 'node:path';
import { resolveAuthorizedPath, sha256Hex } from '../shared/paths.mjs';
import { parseYaml } from '../shared/yaml.mjs';
import { checkStoryInMemory } from '../../skills/story/scripts/core/story-check.mjs';
import { markdownLinks, maskNonVisibleLines } from '../shared/markdown-links.mjs';
import { parseDocument, renumberStory } from '../../skills/story/scripts/core/story-doc.mjs';
import { resolveApplicableAcceptance } from '../../skills/story/scripts/core/story-acceptance.mjs';

const waiting = (reason, unlock_condition) => ({ status: 'waiting', reason, unlock_condition });
const normRel = p => String(p ?? '').replace(/\\/g, '/').replace(/^\/+/, '');
const unique = list => [...new Set(list.filter(Boolean))];
const comparable = p => (process.platform === 'win32' ? p.toLowerCase() : p);
const withinDir = (fileRel, dirRel) => {
  const f = comparable(normRel(fileRel).replace(/\/+$/, ''));
  const d = comparable(normRel(dirRel).replace(/\/+$/, ''));
  if (!d || d === '.') return Boolean(f && !f.startsWith('..'));
  return f === d || f.startsWith(`${d}/`);
};

function slugify(text) {
  return String(text ?? '')
    .trim()
    .toLowerCase()
    .replace(/[`*_~]/g, '')
    .replace(/[^\p{L}\p{N}\s-]/gu, '')
    .replace(/\s+/g, '-')
    .replace(/^-+|-+$/g, '');
}

function readSignedFile(projectRoot, relPath, expectedSha = null) {
  const rel = normRel(relPath);
  if (!rel) return { ok: false, rel, reason: '空路径' };
  let abs;
  try {
    abs = resolveAuthorizedPath(projectRoot, [projectRoot], path.resolve(projectRoot, ...rel.split('/')));
  } catch (err) {
    return { ok: false, rel, reason: String(err?.message ?? err) };
  }
  const st = fs.lstatSync(abs, { throwIfNoEntry: false });
  if (!st || st.isSymbolicLink() || !st.isFile()) return { ok: false, rel, reason: '文件不存在或非普通文件' };
  const bytes = fs.readFileSync(abs);
  const actualSha = sha256Hex(bytes);
  if (expectedSha && actualSha !== expectedSha) {
    return { ok: false, rel, drift: true, reason: `文件摘要漂移（期望 ${expectedSha.slice(0, 12)}，实际 ${actualSha.slice(0, 12)}）` };
  }
  return { ok: true, rel, abs, bytes, sha256: actualSha };
}

function extractSvgReferences(raw) {
  const refs = [];
  for (const m of raw.matchAll(/\b(?:xlink:)?href\s*=\s*["']([^"']+)["']/gi)) refs.push(m[1].trim());
  for (const m of raw.matchAll(/<image\b[^>]*\bsrc\s*=\s*["']([^"']+)["']/gi)) refs.push(m[1].trim());
  for (const m of raw.matchAll(/url\(\s*["']?([^"')]+?)["']?\s*\)/gi)) refs.push(m[1].trim());
  for (const m of raw.matchAll(/@import\s+(?:url\(\s*)?["']([^"']+)["']/gi)) refs.push(m[1].trim());
  return refs.filter(Boolean);
}

/**
 * 纯内存 SVG 结构、安全与交付范围引用校验（零外部子进程，不启动 Python 或渲染器）：
 * - 仅允许片内 `#fragment` 引用与交付范围（`storyDir`）内已声明的同版相对资源；
 * - 越出交付范围、未在本次签入资源中声明或外部网络/脚本引用均按 counterexample 拒收。
 */
function checkSvgInMemory(relPath, text, { storyDir = '', providedFiles = new Map() } = {}) {
  const problems = [];
  const raw = String(text ?? '');
  if (!/<svg\b/i.test(raw)) {
    problems.push(`SVG 资源 ${relPath} 缺少 <svg> 根元素`);
    return problems;
  }
  if (!/xmlns\s*=\s*["']http:\/\/www\.w3\.org\/2000\/svg["']/i.test(raw)) {
    problems.push(`SVG 资源 ${relPath} 缺少标准 SVG 命名空间声明`);
  }
  const vb = /\bviewBox\s*=\s*["']([^"']+)["']/i.exec(raw);
  if (!vb) {
    problems.push(`SVG 资源 ${relPath} 缺少 viewBox 属性`);
  } else {
    const nums = vb[1].trim().split(/[\s,]+/).map(Number);
    if (nums.length !== 4 || nums.some(n => !Number.isFinite(n)) || nums[2] <= 0 || nums[3] <= 0) {
      problems.push(`SVG 资源 ${relPath} 的 viewBox 宽高须为正数`);
    }
  }
  if (/<script\b/i.test(raw) || /\bon[a-z]{2,}\s*=/i.test(raw) || /javascript:/i.test(raw)) {
    problems.push(`SVG 资源 ${relPath} 含有禁止的脚本或事件处理器`);
  }

  const svgDir = path.posix.dirname(normRel(relPath));
  const seenRefs = new Set();
  for (const ref of extractSvgReferences(raw)) {
    if (seenRefs.has(ref)) continue;
    seenRefs.add(ref);
    if (ref.startsWith('#')) continue; // 片内片段引用合法
    if (/^(?:https?:|ftp:|file:|\/\/)/i.test(ref)) {
      problems.push(`SVG 资源 ${relPath} 含有禁止的外部网络或协议引用：${ref}`);
      continue;
    }
    if (/^javascript:/i.test(ref)) {
      problems.push(`SVG 资源 ${relPath} 含有禁止的脚本引用：${ref}`);
      continue;
    }
    if (/^data:/i.test(ref)) {
      if (/^data:\s*image\/(?:png|jpeg|jpg|webp|gif);base64,/i.test(ref)) continue;
      problems.push(`SVG 资源 ${relPath} 含有不受支持的 data URI 引用`);
      continue;
    }
    const filePart = ref.split(/[?#]/, 1)[0];
    let decoded;
    try {
      decoded = decodeURIComponent(filePart);
    } catch {
      problems.push(`SVG 资源 ${relPath} 引用路径无法解码：${ref}`);
      continue;
    }
    if (!decoded || decoded.startsWith('/') || /^[A-Za-z]:/.test(decoded)) {
      problems.push(`SVG 资源 ${relPath} 外部依赖必须为交付范围内相对路径：${ref}`);
      continue;
    }
    const joined = normRel(path.posix.normalize(svgDir && svgDir !== '.' ? `${svgDir}/${decoded}` : decoded));
    if (!joined || joined === '..' || joined.startsWith('../') || (storyDir && !withinDir(joined, storyDir))) {
      problems.push(`SVG 资源 ${relPath} 引用了越出当前交付范围（${storyDir || 'AR'}）的资源：${ref}（解析为 ${joined}）`);
      continue;
    }
    if (!providedFiles.has(joined)) {
      problems.push(`SVG 资源 ${relPath} 引用的相对依赖未随本次交付声明或不可读：${ref}（${joined}）`);
    }
  }
  return problems;
}

function checkInternalAnchors(storyText) {
  const doc = parseDocument(storyText);
  const validSlugs = new Set();
  for (const h of doc.headings) {
    const full = slugify(h.raw);
    const bare = slugify(h.name);
    if (full) validSlugs.add(full);
    if (bare) validSlugs.add(bare);
  }
  const broken = [];
  const maskedLines = maskNonVisibleLines(doc.lines, doc.fenced, { maskInlineCode: true });
  maskedLines.forEach((stripped, i) => {
    if (doc.fenced.has(i)) return;
    for (const link of markdownLinks(stripped).links) {
      if (link.image || !link.target.startsWith('#')) continue;
      let anchor = link.target.slice(1);
      try { anchor = decodeURIComponent(anchor); } catch { /* 保持原样 */ }
      const slug = slugify(anchor);
      if (slug && !validSlugs.has(slug)) {
        broken.push(`第 ${i + 1} 行文内锚点引用 #${anchor} 在当前正文中找不到对应标题`);
      }
    }
  });
  return broken;
}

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

function extractSubjectIdFromRequest(reqFile) {
  if (!reqFile?.ok) return null;
  try {
    const doc = JSON.parse(reqFile.bytes.toString('utf8').replace(/^\uFEFF/, ''));
    return doc?.blueprint?.blueprint_id
      ?? doc?.blueprint_id
      ?? doc?.intake_context?.design_intent?.blueprint_id
      ?? doc?.external_source?.locator
      ?? null;
  } catch {
    return null;
  }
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
  const checked = ['chapters_structure', 'heading_hierarchy', 'deterministic_numbering', 'internal_anchors', 'figure_sources'];
  const evidenceRefs = new Set(baseEvidence);

  const acc = payload.acceptance ?? { kind: 'none', ids: [] };
  const subjectId = extractSubjectIdFromRequest(reqFile);
  const accRes = resolveApplicableAcceptance({
    mode: acc.kind ?? 'none',
    boundIds: acc.ids ?? [],
    subjectId,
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

  const storyText = docRead.bytes.toString('utf8');
  const storyDir = path.posix.dirname(docRead.rel);
  const mem = checkStoryInMemory({
    storyText,
    storyPath: docRead.rel,
    chapters: contractChapters,
    providedFiles,
    applicableIds,
    editorSources: Array.isArray(payload.editor_sources) ? payload.editor_sources : [],
  });
  for (const lk of mem.checked_links) {
    if (evidencePool.has(lk.resolved)) evidenceRefs.add(lk.resolved);
  }
  for (const p of mem.problems) {
    findings.push({
      kind: 'counterexample',
      problem: p,
      evidence: [docRead.rel],
      close_condition: `在当前获准写域内修正 ${docRead.rel}（及受影响的图源/资源）以消除该项结构或编号问题`,
    });
  }

  // 确定性编号、图题与唯一内链反例校验（严格只读）：跳级缺口与确定性编号/图题/内链错误均交 counterexample
  const numbering = renumberStory(storyText, { chapters: contractChapters, headingCounters });
  for (const gap of numbering.gaps) {
    findings.push({
      kind: 'counterexample',
      problem: gap.reason,
      evidence: [docRead.rel],
      close_condition: `在 ${docRead.rel} 第 ${gap.line} 行补齐上级标题层级或调整该标题级别`,
    });
  }
  for (const chg of numbering.changes) {
    if (!chg.error) continue;
    const label = chg.kind === 'heading'
      ? (chg.error_kind === 'duplicate_number' ? '同层重复编号' : chg.error_kind === 'mixed_numbering' ? '同章混用编号与无编号小节' : '小节编号错序')
      : (chg.kind === 'figure_caption' || chg.kind === 'figure_alt' ? '图题编号错序' : '可确定同步的文内旧锚点');
    findings.push({
      kind: 'counterexample',
      problem: `${docRead.rel} 第 ${chg.line} 行存在${label}：当前「${chg.before.trim()}」，应为「${chg.after.trim()}」`,
      evidence: [docRead.rel],
      close_condition: `将 ${docRead.rel} 第 ${chg.line} 行调整为「${chg.after.trim()}」并同步受影响的文内锚点后重核`,
    });
  }

  for (const broken of checkInternalAnchors(storyText)) {
    findings.push({
      kind: 'counterexample',
      problem: broken,
      evidence: [docRead.rel],
      close_condition: `修正 ${docRead.rel} 中指向不存在标题的文内锚点链接`,
    });
  }

  // 对本次已签的正式 SVG 资源做纯内存结构、安全与交付范围依赖检查（不拉起外部子进程）
  const svgResources = resLoad.loaded.filter(r => r.rel.toLowerCase().endsWith('.svg'));
  if (svgResources.length) {
    checked.push('svg_safety');
    for (const svgRes of svgResources) {
      evidenceRefs.add(svgRes.rel);
      for (const prob of checkSvgInMemory(svgRes.rel, svgRes.bytes.toString('utf8'), { storyDir, providedFiles })) {
        findings.push({
          kind: 'counterexample',
          problem: prob,
          evidence: unique([docRead.rel, svgRes.rel]),
          close_condition: `修复 ${svgRes.rel} 的 SVG 根属性、viewBox、禁止脚本/外链或将外部依赖收敛至交付范围内同版声明资源`,
        });
      }
    }
  }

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
    },
  };
}
