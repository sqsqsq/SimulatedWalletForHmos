// story.validate@1 — 纯只读、零写盘、零子进程的 Story 末稿确定性专业校验动作。
import * as fs from 'node:fs';
import * as path from 'node:path';
import { resolveAuthorizedPath, sha256Hex } from '../shared/paths.mjs';
import { parseYaml } from '../shared/yaml.mjs';
import { checkStoryInMemory } from '../../skills/story/scripts/core/story-check.mjs';
import { markdownLinks, maskNonVisibleLines } from '../shared/markdown-links.mjs';
import { parseDocument, renumberStory } from '../../skills/story/scripts/core/story-doc.mjs';

const waiting = (reason, unlock_condition) => ({ status: 'waiting', reason, unlock_condition });
const normRel = p => String(p ?? '').replace(/\\/g, '/').replace(/^\/+/, '');
const unique = list => [...new Set(list.filter(Boolean))];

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

function checkSvgInMemory(relPath, text) {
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
  if (/(?:xlink:)?href\s*=\s*["']\s*https?:/i.test(raw) || /<image\b[^>]*\bsrc\s*=\s*["']\s*https?:/i.test(raw)) {
    problems.push(`SVG 资源 ${relPath} 含有禁止的外部网络引用`);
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

function extractBlueprintCriteriaIds(bp) {
  const ids = [];
  const seen = new Set();
  const push = (val) => {
    const s = typeof val === 'string' ? val.trim() : '';
    if (s && !seen.has(s)) { seen.add(s); ids.push(s); }
  };
  const views = Array.isArray(bp?.design_views) ? bp.design_views : Object.values(bp?.design_views ?? {});
  for (const vw of views) {
    for (const nd of vw?.nodes ?? []) {
      for (const c of nd?.acceptance?.criteria ?? []) push(c?.id);
    }
  }
  for (const flow of bp?.runtime_data_flows ?? []) {
    for (const c of flow?.acceptance?.criteria ?? []) push(c?.id);
  }
  return ids;
}

function resolveAcceptanceFromSources(projectRoot, payload, loadedSources, baseEvidence, findings) {
  const blueprints = [];
  const parseErrors = [];
  for (const src of loadedSources) {
    const ext = path.extname(src.rel).toLowerCase();
    const isBlueprintName = /component-blueprint\.(?:ya?ml|json)$/i.test(src.rel);
    if (ext !== '.yaml' && ext !== '.yml' && ext !== '.json') continue;
    let parsed = null;
    try {
      parsed = ext === '.json'
        ? JSON.parse(src.bytes.toString('utf8').replace(/^\uFEFF/, ''))
        : parseYaml(src.bytes.toString('utf8'), { filePath: src.abs, projectRoot });
    } catch (err) {
      if (isBlueprintName) parseErrors.push({ rel: src.rel, reason: String(err?.message ?? err) });
      continue;
    }
    if (parsed && typeof parsed === 'object' && !Array.isArray(parsed)
      && (Array.isArray(parsed.design_views) || isBlueprintName)) {
      if (!Array.isArray(parsed.design_views)) {
        parseErrors.push({ rel: src.rel, reason: '缺少结构化 design_views 节点' });
      } else {
        blueprints.push({ rel: src.rel, doc: parsed });
      }
    }
  }

  if (parseErrors.length) {
    for (const pe of parseErrors) {
      findings.push({
        kind: 'missing_evidence',
        problem: `已签正式设计原件 ${pe.rel} 无法解析验收条款（${pe.reason}），未从作者表格反推正式编号`,
        evidence: unique([...baseEvidence, pe.rel]),
        close_condition: `修复或补签可读的结构化正式设计原件 ${pe.rel} 后重新校验`,
      });
    }
    return { ids: [], scopeReason: `已签设计原件解析失败（${parseErrors.map(e => e.rel).join('、')}），待补正结构化来源` };
  }
  if (blueprints.length > 1) {
    const paths = blueprints.map(b => b.rel);
    findings.push({
      kind: 'missing_evidence',
      problem: `本次签入来源存在多份正式设计蓝图（${paths.join('、')}），验收分母存在歧义`,
      evidence: unique([...baseEvidence, ...paths]),
      close_condition: '在原请求明确唯一生效的正式设计来源后重新校验',
    });
    return { ids: [], scopeReason: `签入来源含多份正式设计（${paths.join('、')}），存在歧义` };
  }
  if (!blueprints.length) {
    if (payload?.basis?.kind === 'full' || payload?.basis?.design) {
      findings.push({
        kind: 'missing_evidence',
        problem: '当前为设计关联稿件但本次签入 sources 中缺少可读的结构化正式设计蓝图，无法确定正式验收编号分母',
        evidence: unique(baseEvidence),
        close_condition: '将本单正式设计蓝图随签入来源交入后重新校验，不得从正文表格反推编号',
      });
      return { ids: [], scopeReason: '签入来源缺少结构化正式设计蓝图，无法确定正式验收分母' };
    }
    return { ids: [], scopeReason: '已核本次签入来源不含结构化正式设计蓝图，本单无独立正式验收编号集合' };
  }

  const bp = blueprints[0];
  const ids = extractBlueprintCriteriaIds(bp.doc);
  return {
    ids,
    evidenceFile: bp.rel,
    scopeReason: ids.length
      ? `从本次签入正式设计 ${bp.rel} 提取 ${ids.length} 条正式验收编号`
      : `已核本次签入正式设计 ${bp.rel}，当前结构化节点无独立验收编号`,
  };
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

  const docRead = readSignedFile(projectRoot, docSpec.path, docSpec.sha256);
  if (!docRead.ok) {
    return waiting('document_drift', `本次已签正文 ${docSpec.path} 不可读或已变化（${docRead.reason}），请核对同版实物后重试。`);
  }

  const providedFiles = new Map([[docRead.rel, docRead.bytes]]);
  const evidencePool = new Set([docRead.rel]);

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
  const checked = ['chapters_structure', 'heading_hierarchy', 'internal_anchors', 'figure_sources'];
  const evidenceRefs = new Set(baseEvidence);

  const acc = payload.acceptance ?? { kind: 'none', ids: [] };
  let applicableIds = [];
  let scopeReason = null;
  if (acc.kind === 'bound') {
    applicableIds = unique(Array.isArray(acc.ids) ? acc.ids : []);
    checked.push('acceptance_ids');
  } else if (acc.kind === 'from_sources') {
    const resolved = resolveAcceptanceFromSources(projectRoot, payload, srcLoad.loaded, baseEvidence, findings);
    applicableIds = resolved.ids;
    scopeReason = resolved.scopeReason;
    if (resolved.evidenceFile) evidenceRefs.add(resolved.evidenceFile);
    checked.push('acceptance_ids');
  }

  const storyText = docRead.bytes.toString('utf8');
  const mem = checkStoryInMemory({
    storyText,
    storyPath: docRead.rel,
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

  // 仅报真正跳级缺口（如 H2 下直挂 H4），自然业务标题与无小节正文均放行
  const numbering = renumberStory(storyText);
  for (const gap of numbering.gaps) {
    findings.push({
      kind: 'counterexample',
      problem: gap.reason,
      evidence: [docRead.rel],
      close_condition: `在 ${docRead.rel} 第 ${gap.line} 行补齐上级标题层级或调整该标题级别`,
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

  // 对本次已签的正式 SVG 资源做纯内存结构与安全检查（不拉起外部子进程）
  const svgResources = resLoad.loaded.filter(r => r.rel.toLowerCase().endsWith('.svg'));
  if (svgResources.length) {
    checked.push('svg_safety');
    for (const svgRes of svgResources) {
      evidenceRefs.add(svgRes.rel);
      for (const prob of checkSvgInMemory(svgRes.rel, svgRes.bytes.toString('utf8'))) {
        findings.push({
          kind: 'counterexample',
          problem: prob,
          evidence: unique([docRead.rel, svgRes.rel]),
          close_condition: `修复 ${svgRes.rel} 的 SVG 根属性、viewBox 或移除禁止的脚本/外链`,
        });
      }
    }
  }

  for (const ed of edLoad.loaded) evidenceRefs.add(ed.rel);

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
