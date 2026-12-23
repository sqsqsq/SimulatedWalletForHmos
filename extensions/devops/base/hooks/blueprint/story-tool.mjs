#!/usr/bin/env node
// story.local_tool@1 — 获准写域内的本地图形校验、PNG 离线渲染（通过目标工程或 harness 本地 sharp）与授权原件同字节复制。
import * as fs from 'node:fs';
import * as path from 'node:path';
import { spawnSync } from 'node:child_process';
import { createRequire } from 'node:module';
import { fileURLToPath } from 'node:url';
import { resolveAuthorizedPath, sha256Hex } from '../shared/paths.mjs';
import { parseYaml } from '../shared/yaml.mjs';
import { checkStoryInMemory } from '../../skills/story/scripts/core/story-check.mjs';
import { markdownLinks, markdownTarget, maskNonVisibleLines } from '../shared/markdown-links.mjs';
import { parseDocument, renumberStory, storySections } from '../../skills/story/scripts/core/story-doc.mjs';
import { extractAcceptanceFromBlueprint, resolveApplicableAcceptance } from '../../skills/story/scripts/core/story-acceptance.mjs';

const HERE = path.dirname(fileURLToPath(import.meta.url));
const DOCX_SVG = path.resolve(HERE, '..', '..', 'skills', 'story', 'scripts', 'core', 'docx-svg.py');

const waiting = (reason, unlock_condition) => ({ status: 'waiting', reason, unlock_condition });
const normPosix = p => String(p ?? '').replace(/\\/g, '/').replace(/^\/+|\/+$/g, '');
const comparable = p => (process.platform === 'win32' ? p.toLowerCase() : p);
const within = (file, dir) => {
  const f = comparable(normPosix(file)), d = comparable(normPosix(dir));
  return f === d || f.startsWith(`${d}/`);
};

function checkSvgFile(absPath) {
  for (const py of (process.platform === 'win32' ? ['python', 'python3'] : ['python3', 'python'])) {
    const r = spawnSync(py, ['-B', DOCX_SVG, '--check-svg', absPath, '--json'], { encoding: 'utf8', maxBuffer: 16 * 1024 * 1024 });
    if (r.error?.code === 'ENOENT') continue;
    try {
      const parsed = JSON.parse(r.stdout || '{}');
      if (Array.isArray(parsed?.problems)) return parsed;
    } catch {}
    return { ok: false, problems: [r.error?.message || r.stderr?.trim() || r.stdout?.trim() || 'SVG 检查执行失败'] };
  }
  return { ok: false, problems: ['当前环境缺少 python/python3，无法执行 SVG 安检'] };
}

function loadLocalSharp(projectRoot) {
  const roots = [
    path.join(projectRoot, 'package.json'),
    path.join(projectRoot, 'framework', 'harness', 'package.json'),
  ];
  for (const anchor of roots) {
    if (!fs.existsSync(path.dirname(anchor))) continue;
    try {
      const req = createRequire(anchor);
      const sharp = req('sharp');
      if (typeof sharp === 'function') return { ok: true, sharp, from: path.dirname(anchor) };
    } catch { /* 继续查找下一个已授权依赖根 */ }
  }
  return { ok: false, sharp: null, from: null };
}

function isAllowedWrite(relPath, allowedWrites, scratchDir) {
  const rel = normPosix(relPath);
  if (!rel || rel.startsWith('..') || path.isAbsolute(relPath)) return false;
  if (scratchDir && within(rel, scratchDir)) return true;
  for (const domain of allowedWrites ?? []) {
    const dPath = normPosix(domain?.path);
    if (!dPath) continue;
    const match = domain.match === 'exact'
      ? comparable(rel) === comparable(dPath)
      : within(rel, dPath);
    if (!match) continue;
    const excluded = (domain.excludedPrefixes ?? []).some(ex => within(rel, ex));
    if (!excluded) return true;
  }
  return false;
}

function resolveProjectFile(projectRoot, relPath, mustExist) {
  if (typeof relPath !== 'string' || !relPath.trim() || path.isAbsolute(relPath) || /^[A-Za-z]:/.test(relPath)) {
    throw new Error(`路径必须为工程相对路径：${relPath}`);
  }
  const norm = normPosix(relPath);
  if (!norm || norm.split('/').includes('..')) throw new Error(`禁止路径穿越：${relPath}`);
  const abs = resolveAuthorizedPath(projectRoot, [projectRoot], path.resolve(projectRoot, ...norm.split('/')));
  const actualRel = path.relative(fs.realpathSync(projectRoot), abs).split(path.sep).join('/');
  if (comparable(actualRel) !== comparable(norm)) {
    throw new Error(`路径经过链接或别名：${relPath}`);
  }
  if (mustExist) {
    const st = fs.lstatSync(abs, { throwIfNoEntry: false });
    if (!st || st.isSymbolicLink() || !st.isFile()) throw new Error(`输入文件不存在或非普通文件：${relPath}`);
  }
  return { rel: norm, abs };
}

function writeVerifiedBytes(absOut, bytes) {
  fs.mkdirSync(path.dirname(absOut), { recursive: true });
  const existing = fs.lstatSync(absOut, { throwIfNoEntry: false });
  if (existing && (existing.isSymbolicLink() || !existing.isFile())) {
    throw new Error(`输出目标不是普通文件：${absOut}`);
  }
  const wantSha = sha256Hex(bytes);
  fs.writeFileSync(absOut, bytes);
  if (sha256Hex(fs.readFileSync(absOut)) !== wantSha) {
    throw new Error(`输出写后读回摘要不一致：${absOut}`);
  }
  return wantSha;
}

function stampSourceBinding(svgBuf, mmdSha) {
  const text = svgBuf.toString('utf8');
  const marker = `<!-- story-figure-source-sha256:${mmdSha} -->`;
  const cleaned = text.replace(/\s*<!--\s*story-figure-source-sha256:[0-9a-f]{64}\s*-->\s*/gi, '\n');
  const idx = cleaned.lastIndexOf('</svg>');
  const stamped = idx >= 0
    ? `${cleaned.slice(0, idx)}${marker}\n${cleaned.slice(idx)}`
    : `${cleaned.replace(/\s*$/, '')}\n${marker}\n`;
  return Buffer.from(stamped, 'utf8');
}

function classifyScratchInputs(inputs, { projectRoot, docRel, reqRel }) {
  const out = [];
  for (const inp of inputs) {
    const bytes = fs.readFileSync(inp.abs);
    const sha = sha256Hex(bytes);
    const ext = path.extname(inp.rel).toLowerCase();
    const base = { rel: inp.rel, abs: inp.abs, bytes, sha256: sha, ext, role: 'material', parsed: null, parseError: null };
    if (docRel && comparable(inp.rel) === comparable(docRel)) {
      base.role = 'story_document';
      out.push(base);
      continue;
    }
    if (ext === '.json') {
      try {
        const obj = JSON.parse(bytes.toString('utf8').replace(/^\uFEFF/, ''));
        base.parsed = obj;
        if (obj?.artifact === 'requirement-source-materialization@1' && Array.isArray(obj.items)) {
          base.role = 'materialization';
        } else if ((reqRel && comparable(inp.rel) === comparable(reqRel))
          || (obj && typeof obj === 'object' && !Array.isArray(obj) && ('intake' in obj || 'external_source' in obj || 'blueprint_binding' in obj))) {
          base.role = 'request';
        } else if (obj && typeof obj === 'object' && !Array.isArray(obj) && ('design_views' in obj || 'discovery' in obj)) {
          base.role = 'blueprint';
        } else {
          base.role = 'json_input';
        }
      } catch (err) {
        base.role = 'json_invalid';
        base.parseError = String(err?.message ?? err);
      }
      out.push(base);
      continue;
    }
    if (ext === '.yaml' || ext === '.yml') {
      try {
        const obj = parseYaml(bytes.toString('utf8'), { filePath: inp.abs, projectRoot });
        base.parsed = obj;
        if (obj && typeof obj === 'object' && !Array.isArray(obj) && Array.isArray(obj.entries)) {
          base.role = 'knowledge_manifest';
        } else if (obj && typeof obj === 'object' && !Array.isArray(obj) && ('design_views' in obj || 'discovery' in obj)) {
          base.role = 'blueprint';
        } else {
          base.role = 'yaml_input';
        }
      } catch (err) {
        base.role = 'yaml_invalid';
        base.parseError = String(err?.message ?? err);
      }
      out.push(base);
      continue;
    }
    if (ext === '.mmd') base.role = 'figure_source';
    else if (ext === '.svg') base.role = 'figure_svg';
    else if (/\.(?:png|jpe?g|webp|gif|bmp)$/i.test(ext)) base.role = 'image';
    out.push(base);
  }
  return out;
}

function resolveScratchAcceptance(classified) {
  const reqEntry = classified.find(c => c.role === 'request' && c.parsed) ?? null;
  const boundIds = Array.isArray(reqEntry?.parsed?.blueprint_binding?.acceptance_ids)
    ? reqEntry.parsed.blueprint_binding.acceptance_ids : [];
  if (boundIds.length) {
    return resolveApplicableAcceptance({ mode: 'bound', boundIds, partialInput: true });
  }
  const subjectId = reqEntry?.parsed?.blueprint?.blueprint_id
    ?? reqEntry?.parsed?.blueprint_id
    ?? reqEntry?.parsed?.external_source?.locator
    ?? null;
  const sourceDescriptors = classified
    .filter(c => c.ext === '.yaml' || c.ext === '.yml' || c.ext === '.json')
    .map(c => ({ rel: c.rel, sha256: c.sha256, doc: c.parsed, parseError: c.parseError }));
  return resolveApplicableAcceptance({
    mode: 'from_sources',
    subjectId,
    sources: sourceDescriptors,
    partialInput: true,
  });
}

function relLinkFrom(storyDir, targetRel) {
  const clean = normPosix(String(targetRel ?? '').split('#', 1)[0]);
  if (!clean) return '';
  const rel = path.posix.relative(storyDir || '.', clean);
  return markdownTarget(rel || path.posix.basename(clean));
}

function resolveVisibleStoryRefs(storyText, storyDir) {
  const doc = parseDocument(String(storyText ?? ''));
  const sections = storySections(doc.text);
  const appendix = sections.find(s => s.chapterId === '10-appendix') ?? (sections.length === 10 ? sections[9] : null);
  const collectLinks = (rawText) => {
    const sub = parseDocument(String(rawText ?? ''));
    const masked = maskNonVisibleLines(sub.lines, sub.fenced, { maskInlineCode: true });
    const all = new Set();
    const images = new Set();
    for (let i = 0; i < masked.length; i++) {
      if (sub.fenced.has(i)) continue;
      for (const link of markdownLinks(masked[i]).links) {
        const raw = String(link.target ?? '').trim();
        if (!raw || /^(?:https?:|data:|mailto:|#)/i.test(raw)) continue;
        const filePart = raw.split(/[?#]/, 1)[0];
        if (!filePart) continue;
        let dec;
        try { dec = decodeURIComponent(filePart); } catch { continue; }
        if (!dec || path.isAbsolute(dec) || /^[A-Za-z]:/.test(dec)) continue;
        const resolved = storyDir && storyDir !== '.'
          ? path.posix.normalize(`${storyDir}/${dec.replace(/\\/g, '/')}`)
          : path.posix.normalize(dec.replace(/\\/g, '/'));
        if (!resolved || resolved === '..' || resolved.startsWith('../')) continue;
        all.add(comparable(resolved));
        if (link.image) images.add(comparable(resolved));
      }
    }
    const plain = maskNonVisibleLines(sub.lines, sub.fenced, { maskInlineCode: false }).join('\n');
    return { all, images, plain };
  };
  return {
    full: collectLinks(doc.text),
    appendix: appendix ? collectLinks(appendix.text) : { all: new Set(), images: new Set(), plain: '' },
  };
}

function shortSha(sha) {
  const clean = String(sha ?? '').replace(/^sha256:/i, '').trim().toLowerCase();
  return clean.length >= 12 ? clean.slice(0, 12) : '';
}

function textMentionsSha(text, sha) {
  const s = shortSha(sha);
  return Boolean(s && String(text ?? '').toLowerCase().includes(s));
}

function deriveMaterialLedger(classified, { storyPath, storyText = null }) {
  const storyDir = path.posix.dirname(storyPath || 'AR/story.md');
  const inputMap = new Map(classified.map(c => [comparable(c.rel), c]));
  const statusOf = (p) => {
    const clean = normPosix(String(p ?? '').split('#', 1)[0]);
    const hit = clean ? inputMap.get(comparable(clean)) : null;
    return hit
      ? { path: clean, verified_in_input: true, sha256: hit.sha256, rel_link: relLinkFrom(storyDir, clean), status: `verified_in_input (${hit.sha256.slice(0, 12)})` }
      : { path: clean, verified_in_input: false, sha256: null, rel_link: null, status: 'unverified_not_in_input' };
  };
  const storyRefs = storyText !== null ? resolveVisibleStoryRefs(storyText, storyDir) : null;
  const groupsMap = new Map();
  const images = [];
  const seenImages = new Set();
  const pushImage = (img, originGroup) => {
    const clean = normPosix(String(img?.path ?? '').split('#', 1)[0]);
    if (!clean) return;
    const key = `${comparable(clean)}|${String(img?.sha256 ?? '')}`;
    if (seenImages.has(key)) return;
    seenImages.add(key);
    const st = statusOf(clean);
    const entry = {
      source: String(img?.source ?? path.posix.basename(clean)),
      path: clean,
      sha256: img?.sha256 ? String(img.sha256) : st.sha256,
      origin_group: originGroup,
      verified_in_input: st.verified_in_input,
      rel_link: st.rel_link,
      status: st.status,
    };
    if (storyRefs) {
      const refInStory = storyRefs.full.all.has(comparable(clean));
      const inAppendix = storyRefs.appendix.all.has(comparable(clean))
        || storyRefs.appendix.plain.includes(clean)
        || textMentionsSha(storyRefs.appendix.plain, entry.sha256);
      entry.referenced_in_story = refInStory;
      entry.appendix_noted = inAppendix;
      entry.disposition = refInStory ? 'referenced_in_story' : (inAppendix ? 'appendix_noted' : 'pending_disposition');
    }
    images.push(entry);
  };

  for (const entry of classified) {
    if (entry.role !== 'materialization' || !entry.parsed) continue;
    const mat = entry.parsed;
    for (const it of mat.items ?? []) {
      const orig = it?.origin ?? {};
      const ref = normPosix(String(it?.source_ref ?? ''));
      const originName = String(orig.name ?? (ref ? path.posix.basename(ref) : it?.item_id ?? ''));
      const originSha = String(orig.sha256 ?? it?.source_sha256 ?? '');
      const gKey = `${originName}|${originSha}`;
      const grp = groupsMap.get(gKey) ?? {
        origin_name: originName,
        origin_sha256: originSha || null,
        revisions: [],
        total_parts: orig.total_parts ? Number(orig.total_parts) : null,
        received_parts: [],
        missing_parts: [],
        readable_refs: [],
        images: [],
      };
      if (it?.source_revision && !grp.revisions.includes(String(it.source_revision))) {
        grp.revisions.push(String(it.source_revision));
      }
      if (ref) {
        const st = statusOf(ref);
        grp.readable_refs.push({
          item_id: String(it?.item_id ?? ''),
          part: orig.part ? Number(orig.part) : null,
          source_sha256: it?.source_sha256 ? String(it.source_sha256) : st.sha256,
          ...st,
        });
        if (orig.part && orig.total_parts) {
          if (st.verified_in_input) grp.received_parts.push(Number(orig.part));
          else grp.missing_parts.push(Number(orig.part));
        }
      }
      for (const img of orig.images ?? []) {
        pushImage(img, originName);
        if (img?.path) grp.images.push(normPosix(img.path));
      }
      groupsMap.set(gKey, grp);
    }
    for (const img of Array.isArray(mat.standalone_images) ? mat.standalone_images : []) {
      pushImage(img, 'standalone_images');
    }
  }

  const publicationSources = [];
  for (const entry of classified) {
    if (entry.role !== 'request' || !entry.parsed) continue;
    for (const ps of entry.parsed.external_source?.publication_sources ?? []) {
      const rawPath = typeof ps === 'string' ? ps : ps?.path;
      const clean = normPosix(String(rawPath ?? '').split('#', 1)[0]);
      if (!clean) continue;
      const st = statusOf(clean);
      const sha = (typeof ps === 'object' && ps?.sha256) ? String(ps.sha256) : st.sha256;
      const item = { path: clean, sha256: sha, verified_in_input: st.verified_in_input, rel_link: st.rel_link, status: st.status };
      if (storyRefs) {
        item.referenced_in_story = storyRefs.full.all.has(comparable(clean));
        item.appendix_noted = storyRefs.appendix.all.has(comparable(clean))
          || storyRefs.appendix.plain.includes(clean)
          || textMentionsSha(storyRefs.appendix.plain, sha);
      }
      publicationSources.push(item);
      if (/\.(?:png|jpe?g|webp|gif|bmp|svg)$/i.test(clean)) {
        pushImage({ source: path.posix.basename(clean), path: clean, sha256: sha }, 'publication_sources');
      }
    }
  }

  const groups = [...groupsMap.values()].map((grp) => {
    const out = {
      ...grp,
      tail_missing: Boolean(grp.total_parts && grp.missing_parts.includes(grp.total_parts)),
    };
    if (storyRefs) {
      const linked = grp.readable_refs.some(r => storyRefs.appendix.all.has(comparable(r.path)));
      const mentionedWithSha = Boolean(
        grp.origin_name && storyRefs.appendix.plain.includes(grp.origin_name)
        && (textMentionsSha(storyRefs.appendix.plain, grp.origin_sha256)
          || grp.readable_refs.some(r => textMentionsSha(storyRefs.appendix.plain, r.source_sha256))),
      );
      out.appendix_linked = linked;
      out.appendix_accounted = linked || mentionedWithSha;
    }
    return out;
  });

  return {
    groups,
    images,
    publication_sources: publicationSources,
    unaccounted_groups: storyRefs ? groups.filter(g => !g.appendix_accounted).map(g => g.origin_name) : [],
    unaccounted_images: storyRefs ? images.filter(img => img.disposition === 'pending_disposition').map(img => img.path) : [],
  };
}

function parseFrontmatterInMemory(bytes, absPath, projectRoot) {
  const text = Buffer.isBuffer(bytes) ? bytes.toString('utf8') : String(bytes ?? '');
  const m = text.replace(/^\uFEFF/, '').match(/^---\r?\n([\s\S]*?)\r?\n---(?:\r?\n|$)/);
  if (!m) return null;
  try {
    const obj = parseYaml(m[1], { filePath: absPath, projectRoot });
    return obj && typeof obj === 'object' && !Array.isArray(obj) ? obj : null;
  } catch {
    return null;
  }
}

function summarizeFields(dto) {
  const fields = Array.isArray(dto?.fields) ? dto.fields : [];
  return fields.map(f => ({
    field_id: String(f?.field_id ?? f?.name ?? ''),
    type: String(f?.type ?? ''),
    required: f?.required ?? null,
    nullable: f?.nullable ?? null,
    semantics: String(f?.semantics ?? f?.description ?? ''),
  })).filter(f => f.field_id);
}

function deriveBlueprintAndKnowledgeSummary(classified, { projectRoot, storyDir }) {
  const inputMap = new Map(classified.map(c => [comparable(c.rel), c]));
  const contracts = [];
  const featureFlags = [];
  const acceptanceCriteria = [];
  const acceptanceBoundaries = [];
  const gaps = [];

  for (const entry of classified) {
    if (entry.role !== 'blueprint' || !entry.parsed) continue;
    const bp = entry.parsed;
    for (const c of Array.isArray(bp.contracts) ? bp.contracts : []) {
      if (!c || typeof c !== 'object') continue;
      const srcKind = String(c?.provenance?.source_kind ?? '');
      const statusLabel = srcKind === 'code' ? '同版实现' : (String(c?.status ?? '').includes('pending') ? '待决' : '设计契约');
      const op = typeof c.operation === 'string'
        ? c.operation
        : [c.operation?.operation_id, c.operation?.direction, c.operation?.version].filter(Boolean).join(' / ');
      contracts.push({
        source: entry.rel,
        contract_id: String(c.contract_id ?? ''),
        operation: op,
        owner: String(c.owner ?? ''),
        authority_label: statusLabel,
        request_fields: summarizeFields(c.request_dto ?? c.request),
        response_fields: summarizeFields(c.response_dto ?? c.response),
        errors: c.errors ?? null,
      });
    }
    for (const view of Array.isArray(bp.design_views) ? bp.design_views : []) {
      for (const node of Array.isArray(view?.nodes) ? view.nodes : []) {
        for (const iface of Array.isArray(node?.contracts?.interfaces) ? node.contracts.interfaces : []) {
          const methods = Array.isArray(iface?.methods)
            ? iface.methods.map(m => `${m?.name ?? ''}(${Array.isArray(m?.params) ? m.params.join(', ') : ''}) -> ${m?.return ?? ''}`)
            : [];
          contracts.push({
            source: entry.rel,
            contract_id: `${iface?.module ?? node?.module ?? ''}:${iface?.class ?? node?.node_id ?? ''}`,
            operation: methods.join('; '),
            owner: String(node?.owner ?? ''),
            authority_label: String(node?.provenance?.source_kind ?? '') === 'code' ? '同版实现' : '设计契约',
            request_fields: [],
            response_fields: [],
            errors: null,
          });
        }
        for (const cr of Array.isArray(node?.acceptance?.criteria) ? node.acceptance.criteria : []) {
          if (cr?.id) acceptanceCriteria.push({ id: String(cr.id), description: String(cr.description ?? ''), expected_result: String(cr.expected_result ?? '') });
        }
        for (const bd of Array.isArray(node?.acceptance?.boundaries) ? node.acceptance.boundaries : []) {
          if (bd?.id) acceptanceBoundaries.push({ id: String(bd.id), condition: String(bd.condition ?? bd.description ?? '') });
        }
      }
      for (const flow of Array.isArray(view?.runtime_data_flows) ? view.runtime_data_flows : []) {
        for (const cr of Array.isArray(flow?.acceptance?.criteria) ? flow.acceptance.criteria : []) {
          if (cr?.id) acceptanceCriteria.push({ id: String(cr.id), description: String(cr.description ?? ''), expected_result: String(cr.expected_result ?? '') });
        }
        for (const bd of Array.isArray(flow?.acceptance?.boundaries) ? flow.acceptance.boundaries : []) {
          if (bd?.id) acceptanceBoundaries.push({ id: String(bd.id), condition: String(bd.condition ?? bd.description ?? '') });
        }
      }
    }
    if (bp.app_lens?.feature_flags !== undefined) {
      featureFlags.push({ source: entry.rel, feature_flags: bp.app_lens.feature_flags });
    }
    for (const g of Array.isArray(bp.decisions_and_gaps?.gaps) ? bp.decisions_and_gaps.gaps : []) {
      gaps.push({
        source: entry.rel,
        gap_id: String(g?.gap_id ?? g?.id ?? ''),
        summary: String(g?.summary ?? g?.description ?? (typeof g === 'string' ? g : '')),
        authority_label: '待决',
      });
    }
  }

  const enabledKnowledge = [];
  for (const entry of classified) {
    if (entry.role !== 'knowledge_manifest' || !entry.parsed) continue;
    const manifestDir = path.posix.dirname(entry.rel);
    for (const row of entry.parsed.entries ?? []) {
      if (!row?.enabled) continue;
      const relPath = normPosix(path.posix.join(manifestDir, String(row.path ?? '')));
      const hit = inputMap.get(comparable(relPath)) ?? null;
      const fm = hit ? parseFrontmatterInMemory(hit.bytes, hit.abs, projectRoot) : null;
      enabledKnowledge.push({
        path: relPath,
        entry: String(row.path ?? ''),
        verified_in_input: Boolean(hit),
        rel_link: hit ? relLinkFrom(storyDir, relPath) : null,
        kind: fm?.kind ? String(fm.kind) : null,
        form: fm?.form ? String(fm.form) : null,
        applies_when: fm?.applies_when ?? null,
        status: hit ? `verified_in_input (${hit.sha256.slice(0, 12)})` : 'unverified_not_in_input',
      });
    }
  }

  return {
    contracts,
    feature_flags: featureFlags,
    acceptance: { criteria: acceptanceCriteria, boundaries: acceptanceBoundaries },
    gaps,
    enabled_knowledge: enabledKnowledge,
  };
}

function buildPrewriteScratchMarkdown(classified, { projectRoot, docRel, outputRoot }) {
  const storyPath = docRel || (outputRoot ? normPosix(`${outputRoot}/AR/story.md`) : 'AR/story.md');
  const storyDir = path.posix.dirname(storyPath);
  const docEntry = classified.find(c => c.role === 'story_document') ?? null;
  const ledger = deriveMaterialLedger(classified, {
    storyPath,
    storyText: docEntry ? docEntry.bytes.toString('utf8') : null,
  });
  const bpSummary = deriveBlueprintAndKnowledgeSummary(classified, { projectRoot, storyDir });
  const inputMap = new Map(classified.map(c => [comparable(c.rel), c]));
  const statusOf = (p) => {
    const clean = normPosix(String(p ?? '').split('#', 1)[0]);
    const hit = clean ? inputMap.get(comparable(clean)) : null;
    return hit
      ? { verified: true, label: `verified_in_input (${hit.sha256.slice(0, 12)})`, link: relLinkFrom(storyDir, clean) }
      : { verified: false, label: 'unverified_not_in_input', link: null };
  };
  const lines = [
    '# 写前材料定位与相对链接视图（临时辅助）',
    '',
    `- 基准正文路径：\`${storyPath}\`（相对链接起点：\`${storyDir}\`）`,
    '- 边界说明：本视图仅解析本次显式传入的输入，未传入的文件统一标记为 `unverified_not_in_input`（不递归读盘，不代表材料范围已全，不进入交付清单）。',
    '',
    '## 已传入输入',
    '',
    '| 角色 | 工程相对路径 | SHA-256（前 12 位） |',
    '|---|---|---|',
    ...classified.map(c => `| ${c.role} | \`${c.rel}\` | \`${c.sha256.slice(0, 12)}\` |`),
  ];

  for (const entry of classified) {
    if (entry.role === 'materialization' && entry.parsed) {
      const mat = entry.parsed;
      lines.push('', `## 物化清单与材料组（\`${entry.rel}\`）`, '');
      lines.push(`- blueprint_id: \`${mat.blueprint_id ?? ''}\`，component_id: \`${mat.component_id ?? ''}\`，条目数：${(mat.items ?? []).length}`);
      lines.push('', '| 原件组 | 固定版本或摘要 | 可读相对链接（仅已传入给已核链接） | 关联材料图 | 状态与去向 |', '|---|---|---|---|---|');
      for (const g of ledger.groups) {
        const ver = [g.revisions.map(r => `rev=${r}`).join(','), g.origin_sha256 ? `orig=${String(g.origin_sha256).slice(0, 19)}` : null].filter(Boolean).join(' / ');
        const links = g.readable_refs.map(r => (r.verified_in_input
          ? `[${g.origin_name}${r.part ? `（${r.part}/${g.total_parts}）` : ''}](${r.rel_link})`
          : `\`${r.path}\`（未传入）`)).join('；');
        const stCol = g.readable_refs.map(r => `\`${r.status}\``).join('；');
        const disp = docEntry ? (g.appendix_accounted ? '；附录已覆盖' : '；待在附录链接或标明摘要') : '';
        const imgCol = g.images.length ? g.images.map(p => `\`${p}\``).join('、') : '无';
        lines.push(`| \`${g.origin_name}\` | ${ver || '—'} | ${links || '—'} | ${imgCol} | ${stCol}${disp} |`);
      }
      const shardGroups = ledger.groups.filter(g => g.total_parts);
      if (shardGroups.length) {
        lines.push('', '### 分片材料核对（须确认末片再定尾部例外）', '');
        for (const grp of shardGroups) {
          const gotParts = grp.received_parts.map(p => `${p}/${grp.total_parts}`).join('、') || '无';
          const missParts = grp.readable_refs.filter(r => !r.verified_in_input && r.part).map(r => `${r.part}/${grp.total_parts}（\`${r.path}\`）`).join('、');
          const tailNote = grp.tail_missing ? '；**末片未传入，不得定尾部例外**' : '';
          lines.push(`- \`${grp.origin_name}\`（总 ${grp.total_parts} 片，orig=${String(grp.origin_sha256 ?? '').slice(0, 19)}）：已传入 [${gotParts}]${missParts ? `；未传入 [${missParts}]（unverified_not_in_input）` : '；全部已传入'}${tailNote}`);
        }
      }
    } else if (entry.role === 'request' && entry.parsed) {
      const req = entry.parsed;
      lines.push('', `## 原请求（\`${entry.rel}\`）`, '');
      if (req.blueprint_id) lines.push(`- blueprint_id: \`${req.blueprint_id}\``);
      if (req.external_source?.locator) lines.push(`- external_source.locator: \`${req.external_source.locator}\``);
      const accIds = req.blueprint_binding?.acceptance_ids ?? [];
      if (accIds.length) lines.push(`- 绑定验收编号：${accIds.map(id => `\`${id}\``).join('、')}`);
      const matRef = req.external_source?.materialization;
      if (matRef) {
        const st = statusOf(matRef);
        lines.push(`- 物化清单引用：\`${matRef}\`（\`${st.label}\`）`);
      }
      for (const ms of req.external_source?.material_sources ?? []) {
        const st = statusOf(ms);
        lines.push(`- 辅助材料：${st.verified ? `[${ms}](${st.link})` : `\`${ms}\``}（\`${st.label}\`）`);
      }
      for (const ps of ledger.publication_sources) {
        const shaNote = ps.sha256 ? `，sha=${String(ps.sha256).slice(0, 19)}` : '';
        lines.push(`- 出版来源（publication_sources）：${ps.verified_in_input ? `[${ps.path}](${ps.rel_link})` : `\`${ps.path}\``}（\`${ps.status}\`${shaNote}）`);
      }
      for (const gap of req.external_source?.missing_materials ?? []) {
        lines.push(`- 缺件记录：${gap.kind ?? 'unknown'} — ${gap.reason ?? ''}`);
      }
    } else if (entry.role === 'blueprint' && entry.parsed) {
      const bp = entry.parsed;
      const accIds = extractAcceptanceFromBlueprint(bp).ids;
      lines.push('', `## 正式设计（\`${entry.rel}\`）`, '');
      if (bp.blueprint_id) lines.push(`- blueprint_id: \`${bp.blueprint_id}\``);
      if (accIds.length) lines.push(`- 正式验收编号：${accIds.map(id => `\`${id}\``).join('、')}`);
      for (const sc of bp.discovery?.inputs?.current_scope_items ?? []) {
        const ref = String(sc.source_ref ?? sc.provenance?.source_ref ?? '');
        const st = statusOf(ref);
        lines.push(`- 范围条目 \`${sc.item_id ?? ''}\`：${st.verified ? `[${ref}](${st.link})` : `\`${ref}\``}（\`${st.label}\`）`);
      }
    } else if (entry.role === 'knowledge_manifest' && entry.parsed) {
      const manifestDir = path.posix.dirname(entry.rel);
      lines.push('', `## 项目知识清单（\`${entry.rel}\`）`, '');
      lines.push('| 条目路径 | 状态 | 相对链接与传入校验 |', '|---|---|---|');
      for (const row of entry.parsed.entries ?? []) {
        const relPath = normPosix(path.posix.join(manifestDir, String(row?.path ?? '')));
        const st = statusOf(relPath);
        const linkCell = st.verified ? `[${row.path}](${st.link})` : `\`${relPath}\`（\`${st.label}\`）`;
        lines.push(`| \`${row?.path ?? ''}\` | ${row?.enabled ? 'enabled' : 'disabled'} | ${linkCell} |`);
      }
    }
  }

  if (ledger.images.length) {
    lines.push('', '## 签入材料图去向（不强制全贴正文，须就近引用或在附录写明仅取图/未采用原因）', '');
    lines.push('| 图源 | 归属 | 摘要 | 相对链接 | 状态与去向 |', '|---|---|---|---|---|');
    for (const img of ledger.images) {
      const linkCell = img.verified_in_input ? `[${img.source}](${img.rel_link})` : `\`${img.path}\`（unverified_not_in_input）`;
      const disp = docEntry ? ` / ${img.disposition}` : '';
      lines.push(`| ${img.source} | \`${img.origin_group}\` | \`${String(img.sha256 ?? '').slice(0, 19)}\` | ${linkCell} | \`${img.status}\`${disp} |`);
    }
  }

  if (bpSummary.contracts.length || bpSummary.feature_flags.length || bpSummary.acceptance.criteria.length || bpSummary.acceptance.boundaries.length || bpSummary.gaps.length || bpSummary.enabled_knowledge.length) {
    lines.push('', '## 附录契约、开关、验收与启用规约对照摘要（区分设计契约 / 同版实现 / 待决）', '');
    if (bpSummary.contracts.length) {
      lines.push('### 契约与接口', '', '| 契约标识 | 来源分类 | 操作与字段（请求/响应） | 错误/说明 |', '|---|---|---|---|');
      for (const c of bpSummary.contracts) {
        const reqF = c.request_fields.map(f => `${f.field_id}:${f.type}${f.required ? '*' : ''}${f.nullable ? '?' : ''}`).join(', ');
        const resF = c.response_fields.map(f => `${f.field_id}:${f.type}${f.required ? '*' : ''}${f.nullable ? '?' : ''}`).join(', ');
        const detail = [c.operation, reqF ? `req=[${reqF}]` : null, resF ? `res=[${resF}]` : null].filter(Boolean).join('；');
        const errTxt = c.errors ? JSON.stringify(c.errors) : '—';
        lines.push(`| \`${c.contract_id}\` | ${c.authority_label} | ${detail || '—'} | ${errTxt} |`);
      }
    }
    if (bpSummary.feature_flags.length) {
      lines.push('', '### 特性开关（`app_lens.feature_flags`）', '');
      for (const ff of bpSummary.feature_flags) {
        lines.push(`- \`${ff.source}\`：${JSON.stringify(ff.feature_flags)}`);
      }
    }
    if (bpSummary.acceptance.criteria.length || bpSummary.acceptance.boundaries.length) {
      lines.push('', '### 验收条款与边界', '');
      for (const cr of bpSummary.acceptance.criteria) {
        lines.push(`- \`${cr.id}\`（条款）：${cr.description}${cr.expected_result ? ` → ${cr.expected_result}` : ''}`);
      }
      for (const bd of bpSummary.acceptance.boundaries) {
        lines.push(`- \`${bd.id}\`（边界）：${bd.condition}`);
      }
    }
    if (bpSummary.gaps.length) {
      lines.push('', '### 待决缺口（待决）', '');
      for (const g of bpSummary.gaps) {
        lines.push(`- \`${g.gap_id || 'gap'}\`（${g.authority_label}）：${g.summary}`);
      }
    }
    if (bpSummary.enabled_knowledge.length) {
      lines.push('', '### 已启用知识条目摘要', '');
      for (const k of bpSummary.enabled_knowledge) {
        const link = k.verified_in_input ? `[${k.entry}](${k.rel_link})` : `\`${k.path}\``;
        const meta = k.verified_in_input
          ? `kind=${k.kind ?? '—'}, form=${k.form ?? '—'}, applies_when=${JSON.stringify(k.applies_when ?? '')}`
          : k.status;
        lines.push(`- ${link}：${meta}`);
      }
    }
  }
  return `${lines.join('\n')}\n`;
}

function buildPrecheckScratchJson(classified, docEntry, { projectRoot }) {
  const providedFiles = new Map(classified.map(c => [c.rel, c.bytes]));
  const accRes = resolveScratchAcceptance(classified);
  const applicableIds = accRes.ids;
  const storyText = docEntry.bytes.toString('utf8');
  const check = checkStoryInMemory({
    storyText,
    storyPath: docEntry.rel,
    providedFiles,
    applicableIds,
  });
  const numbering = renumberStory(storyText);
  const ledger = deriveMaterialLedger(classified, { storyPath: docEntry.rel, storyText });
  const bpSummary = deriveBlueprintAndKnowledgeSummary(classified, {
    projectRoot,
    storyDir: path.posix.dirname(docEntry.rel),
  });
  const unverifiedScope = [
    '临时自查不进入正式交付清单，也不替代宿主收件与独立审读',
    '自查后若修改正文、图或依据，旧 checked_document_sha256 即失效，须重新核对',
    ...accRes.unverified_scope,
  ];
  for (const g of accRes.gaps) unverifiedScope.push(g.problem);
  if (check.acceptance_gap) unverifiedScope.push(check.acceptance_gap);
  if (check.unverified_not_in_input.length) {
    unverifiedScope.push(`有 ${check.unverified_not_in_input.length} 项正文引用的本地文件或图源未随本次输入传入，已记入 unverified_not_in_input 且未读盘`);
  }
  for (const c of classified) {
    if (c.parseError) unverifiedScope.push(`输入 ${c.rel} 解析失败（${c.parseError}），未参与结构对照`);
  }
  return {
    kind: 'story_precheck_scratch_view',
    document: docEntry.rel,
    checked_document_sha256: docEntry.sha256,
    checked_inputs: classified.map(c => ({ path: c.rel, role: c.role, sha256: c.sha256 })),
    ok: check.ok,
    structure_ok: check.structure_ok,
    problems: check.problems,
    acceptance_checked: check.acceptance_checked,
    acceptance_ids_checked: applicableIds,
    acceptance_gap: check.acceptance_gap,
    checked_links: check.checked_links,
    material_ledger: ledger,
    blueprint_summary: bpSummary,
    numbering: {
      changed: numbering.changed,
      changes: numbering.changes,
      updated_links: numbering.updated_links,
      ambiguous_links: numbering.ambiguous_links,
      gaps: numbering.gaps,
    },
    unverified_not_in_input: check.unverified_not_in_input,
    unverified_scope: unverifiedScope,
  };
}

export default async function runStoryLocalTool(payload = {}) {
  const projectRoot = typeof payload?.project_root === 'string' && payload.project_root.trim()
    ? fs.realpathSync(payload.project_root) : null;
  if (!projectRoot) return waiting('invalid_tool_input', '缺少有效的 project_root，无法确认本次工具工作范围。');

  const rawInputs = Array.isArray(payload?.input) ? payload.input : (typeof payload?.input === 'string' ? [payload.input] : []);
  const rawOutputs = Array.isArray(payload?.output) ? payload.output : (typeof payload?.output === 'string' ? [payload.output] : []);
  const allowedWrites = Array.isArray(payload?.allowed_writes) ? payload.allowed_writes : [];
  const scratchDir = typeof payload?.scratch_dir === 'string' && payload.scratch_dir.trim() ? normPosix(payload.scratch_dir) : null;
  const outputRoot = typeof payload?.output_root === 'string' && payload.output_root.trim() ? normPosix(payload.output_root) : null;

  if (!rawInputs.length || !rawOutputs.length) {
    return waiting('invalid_tool_input', '必须同时提供非空的 input 与 output 工程相对路径。');
  }
  if (!allowedWrites.length && !scratchDir) {
    return waiting('output_outside_scope', '缺少真实获准写域 allowed_writes，拒绝写入。');
  }

  let inputs, outputs;
  try {
    inputs = rawInputs.map(p => resolveProjectFile(projectRoot, p, true));
    outputs = rawOutputs.map(p => resolveProjectFile(projectRoot, p, false));
  } catch (e) {
    return waiting('path_not_authorized', String(e?.message ?? e));
  }

  for (const out of outputs) {
    if (outputRoot && !within(out.rel, outputRoot) && !(scratchDir && within(out.rel, scratchDir))) {
      return waiting('output_outside_scope', `输出路径越出本单 output_root：${out.rel}`);
    }
    if (!isAllowedWrite(out.rel, allowedWrites, scratchDir)) {
      return waiting('output_outside_scope', `输出路径不在本次获准写域内：${out.rel}`);
    }
  }

  const observations = [];
  const exts = inputs.map(i => path.extname(i.rel).toLowerCase());
  const singleScratchOut = outputs.length === 1 && Boolean(scratchDir && within(outputs[0].rel, scratchDir));
  const singleOutExt = outputs.length === 1 ? path.extname(outputs[0].rel).toLowerCase() : '';
  const isSameExtSingleCopy = inputs.length === 1 && exts[0] === singleOutExt;

  // 情况 0：受管临时目录（scratch_dir）内的两种派生辅助视图（正式目录绝不触发；同扩展名一对一仍走原件复制）
  if (singleScratchOut && (singleOutExt === '.md' || singleOutExt === '.json') && !isSameExtSingleCopy) {
    const docRel = typeof payload?.document === 'string' && payload.document.trim()
      ? normPosix(payload.document)
      : (outputRoot ? normPosix(`${outputRoot}/AR/story.md`) : null);
    const reqRel = typeof payload?.request_file === 'string' && payload.request_file.trim()
      ? normPosix(payload.request_file)
      : null;
    const classified = classifyScratchInputs(inputs, { projectRoot, docRel, reqRel });
    const docEntry = classified.find(c => c.role === 'story_document') ?? null;

    if (singleOutExt === '.json') {
      if (!docEntry) {
        return waiting(
          'missing_story_document',
          '交前结构自查必须显式传入本次签发正文路径（与签发 document 一致），不按普通文件名猜测正文身份。',
        );
      }
      const report = buildPrecheckScratchJson(classified, docEntry, { projectRoot });
      const reportBuf = Buffer.from(`${JSON.stringify(report, null, 2)}\n`, 'utf8');
      const sha = writeVerifiedBytes(outputs[0].abs, reportBuf);
      observations.push(
        `${outputs[0].rel}：已生成交前结构自查视图（sha256:${sha.slice(0, 16)}，checked_document_sha256:${report.checked_document_sha256.slice(0, 16)}，problems=${report.problems.length}，unverified=${report.unverified_not_in_input.length}）`,
      );
      return { status: 'success', outputs: [outputs[0].rel], observations };
    }

    const structuredRoles = new Set(['materialization', 'request', 'blueprint', 'knowledge_manifest']);
    const hasStructured = classified.some(c => structuredRoles.has(c.role));
    if (!hasStructured) {
      return waiting(
        'unsupported_scratch_input',
        '写前定位视图需要至少传入一份已识别的物化清单、原请求、正式设计或知识清单（禁止按文件名猜身份）。',
      );
    }
    const mdText = buildPrewriteScratchMarkdown(classified, { projectRoot, docRel, outputRoot });
    const mdBuf = Buffer.from(mdText, 'utf8');
    const sha = writeVerifiedBytes(outputs[0].abs, mdBuf);
    observations.push(
      `${outputs[0].rel}：已生成写前相对链接与定位视图（sha256:${sha.slice(0, 16)}，输入 ${classified.length} 份，未传入文件均标 unverified_not_in_input）`,
    );
    return { status: 'success', outputs: [outputs[0].rel], observations };
  }

  const svgInputs = inputs.filter((_, i) => exts[i] === '.svg');
  const mmdInputs = inputs.filter((_, i) => exts[i] === '.mmd');
  const isSvgPairWithMmd = svgInputs.length === 1 && mmdInputs.length === 1 && inputs.length === 2;
  const isPureSvg = svgInputs.length === inputs.length;

  // 情况 1：同号 [SVG, MMD] 增强交付，或单/多 SVG 校验与渲染（拒绝无用途的多输入错配）
  if (isSvgPairWithMmd || isPureSvg) {
    if (isSvgPairWithMmd) {
      const svgStem = path.basename(svgInputs[0].rel, '.svg');
      const mmdStem = path.basename(mmdInputs[0].rel, '.mmd');
      if (svgStem !== mmdStem) {
        return waiting('figure_id_mismatch', `SVG 与 Mermaid 源图号不一致：${svgInputs[0].rel} vs ${mmdInputs[0].rel}`);
      }
    } else if (svgInputs.length > 1 && svgInputs.length !== outputs.length) {
      return waiting('io_count_mismatch', `多 SVG 输入数量（${svgInputs.length}）与输出数量（${outputs.length}）不匹配，每份输入须有明确输出。`);
    }

    let boundMmdSha = null;
    if (isSvgPairWithMmd) {
      const mmdText = fs.readFileSync(mmdInputs[0].abs, 'utf8').replace(/\r\n/g, '\n');
      if (!mmdText.trim()) {
        return waiting('empty_input', `关联 Mermaid 源为空：${mmdInputs[0].rel}`);
      }
      boundMmdSha = sha256Hex(Buffer.from(mmdText, 'utf8'));
    }

    const verifiedSvgs = new Map();
    for (const inp of svgInputs) {
      const check = checkSvgFile(inp.abs);
      if (!check.ok || check.problems?.length) {
        return waiting('invalid_svg_source', `SVG 安检未通过（${inp.rel}）：${(check.problems ?? ['结构无效']).join('；')}`);
      }
      const rawBytes = fs.readFileSync(inp.abs);
      verifiedSvgs.set(inp.rel, boundMmdSha ? stampSourceBinding(rawBytes, boundMmdSha) : rawBytes);
    }

    // 先对所有目标格式与依赖同一输入的可生成性做前置预检，全部通过后再落盘，失败时清晰报告任何已落盘件
    for (const out of outputs) {
      const outExt = path.extname(out.rel).toLowerCase();
      if (outExt !== '.svg' && outExt !== '.png') {
        return waiting('unsupported_output_format', `SVG 输入仅支持输出 .svg 或 .png，读到：${out.rel}`);
      }
    }

    const needsPng = outputs.some(o => path.extname(o.rel).toLowerCase() === '.png');
    let sharpLoader = null;
    if (needsPng) {
      sharpLoader = loadLocalSharp(projectRoot);
      if (!sharpLoader.ok) {
        return waiting(
          'renderer_unavailable',
          '目标工程及 framework/harness 未安装本地 sharp 渲染器，无法生成实际 PNG 查看件；请保留正式 Mermaid 或在目标环境安装 sharp 后重试。',
        );
      }
    }

    const plannedWrites = [];
    for (let idx = 0; idx < outputs.length; idx++) {
      const out = outputs[idx];
      const src = svgInputs.length === outputs.length ? svgInputs[idx] : svgInputs[0];
      const svgBytes = verifiedSvgs.get(src.rel);
      const outExt = path.extname(out.rel).toLowerCase();
      if (outExt === '.svg') {
        plannedWrites.push({ out, src, kind: 'svg', bytes: svgBytes });
      } else {
        try {
          const instance = sharpLoader.sharp(svgBytes);
          const pngBuf = await instance.png().toBuffer();
          if (!pngBuf?.length) {
            return waiting('render_failed', `本地 sharp 渲染 ${src.rel} 返回空字节，未写入任何目标文件。`);
          }
          const meta = typeof sharpLoader.sharp(pngBuf).metadata === 'function'
            ? await sharpLoader.sharp(pngBuf).metadata().catch(() => ({}))
            : {};
          const dims = meta?.width && meta?.height ? `${meta.width}x${meta.height}` : `${pngBuf.length}B`;
          plannedWrites.push({ out, src, kind: 'png', bytes: pngBuf, dims });
        } catch (e) {
          return waiting('render_failed', `本地 sharp 渲染 ${src.rel} 失败（${e?.message ?? e}），未写入任何目标文件。`);
        }
      }
    }

    const produced = [];
    for (const plan of plannedWrites) {
      try {
        const sha = writeVerifiedBytes(plan.out.abs, plan.bytes);
        produced.push(plan.out.rel);
        if (plan.kind === 'svg') {
          observations.push(`${plan.out.rel}：已校验并写入正式 SVG（sha256:${sha.slice(0, 16)}${boundMmdSha ? `，绑定图源 ${boundMmdSha.slice(0, 12)}` : ''}）`);
        } else {
          observations.push(`${plan.out.rel}：已由 ${plan.src.rel} 经本地 sharp 渲染为 PNG（${plan.dims}），请按交付宽度核对文字与裁切`);
        }
      } catch (e) {
        return {
          ...waiting('write_failed', `写入 ${plan.out.rel} 失败（${e?.message ?? e}）${produced.length ? `；已落盘文件：${produced.join('、')}` : '；尚未写入文件'}`),
          written_outputs: produced,
        };
      }
    }
    return { status: 'success', outputs: produced, observations };
  }

  // 情况 2：授权原件同字节复制（如原型图、评审原件副本进入 attachments / original）
  if (inputs.length !== outputs.length) {
    return waiting('io_count_mismatch', `非 SVG 原件复制要求 input 与 output 数量一致（当前 ${inputs.length} vs ${outputs.length}）。`);
  }
  const produced = [];
  for (let i = 0; i < inputs.length; i++) {
    const inp = inputs[i], out = outputs[i];
    if (path.extname(inp.rel).toLowerCase() !== path.extname(out.rel).toLowerCase()) {
      return waiting('extension_mismatch', `原件同字节复制不得改扩展名：${inp.rel} → ${out.rel}`);
    }
    const bytes = fs.readFileSync(inp.abs);
    if (!bytes.length) return waiting('empty_input', `输入原件为空文件：${inp.rel}`);
    const sha = writeVerifiedBytes(out.abs, bytes);
    produced.push(out.rel);
    observations.push(`${out.rel}：已从 ${inp.rel} 同字节复制并核验读回（sha256:${sha.slice(0, 16)}）`);
  }
  return { status: 'success', outputs: produced, observations };
}

// 命令行直接调用入口（与默认导出共用同一校验与渲染逻辑，仅接收实际获准写域）
if (process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  const args = process.argv.slice(2);
  const all = flag => {
    const out = [];
    for (let i = 0; i < args.length; i++) if (args[i] === flag && args[i + 1]) out.push(args[++i]);
    return out;
  };
  const one = flag => all(flag)[0] ?? null;
  const payload = {
    project_root: one('--project-root') ?? process.cwd(),
    output_root: one('--output-root'),
    document: one('--document'),
    request_file: one('--request-file'),
    scratch_dir: one('--scratch-dir'),
    input: all('--input'),
    output: all('--output'),
    // 精确文件授权默认 exact，仅显式目录前缀（以 / 结尾）按目录匹配，不把单文件授权扩成整棵目录
    allowed_writes: all('--allowed-write').map(p => ({
      path: p,
      match: /[\\/]$/.test(String(p)) ? 'prefix' : 'exact',
    })),
  };
  runStoryLocalTool(payload).then((res) => {
    process.stdout.write(`${JSON.stringify(res, null, 2)}\n`);
    if (res.status !== 'success') process.exitCode = 1;
  }).catch((err) => {
    process.stderr.write(`[story-tool] ${err?.message ?? err}\n`);
    process.exitCode = 2;
  });
}
