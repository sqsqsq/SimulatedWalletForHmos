#!/usr/bin/env node
// 获准写域内的写前视图、交前自查、就地编号、图形安检与 PNG 离线渲染、授权原件同字节复制。
import * as fs from 'node:fs';
import * as path from 'node:path';
import { spawnSync } from 'node:child_process';
import { createRequire } from 'node:module';
import { fileURLToPath } from 'node:url';
import { resolveAuthorizedPath, sha256Hex } from '../shared/paths.mjs';
import { parseYaml } from '../shared/yaml.mjs';
import { checkStoryInMemory, loadChapterContract } from '../../skills/story/scripts/core/story-check.mjs';
import { checkSvgText, svgBinding } from '../../skills/story/scripts/core/figures.mjs';
import { markdownTarget } from '../shared/markdown-links.mjs';
import { renumberStory } from '../../skills/story/scripts/core/story-doc.mjs';
import { classifyBlueprintSource, extractAcceptanceFromBlueprint, resolveApplicableAcceptance } from '../../skills/story/scripts/core/story-acceptance.mjs';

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

function classifyScratchInputs(inputs, { projectRoot, docRel, reqRel, subjectId }) {
  const isDesign = (rel, sha256, doc) => classifyBlueprintSource({ rel, sha256, doc }, { subjectId }).kind === 'blueprint';
  const out = [];
  for (const inp of inputs) {
    const bytes = fs.readFileSync(inp.abs);
    const sha = sha256Hex(bytes);
    const ext = path.extname(inp.rel).toLowerCase();
    const base = { rel: inp.rel, abs: inp.abs, bytes, sha256: sha, ext, role: 'material', parsed: null, parseError: null };
    const known = docRel && comparable(inp.rel) === comparable(docRel) ? 'story_document' : reqRel && comparable(inp.rel) === comparable(reqRel) ? 'request' : null;
    if (known) { out.push({ ...base, role: known }); continue; }
    if (ext === '.json') {
      try {
        const obj = JSON.parse(bytes.toString('utf8').replace(/^\uFEFF/, ''));
        base.parsed = obj;
        if (obj?.artifact === 'requirement-source-materialization@1' && Array.isArray(obj.items)) {
          base.role = 'materialization';
        } else if (isDesign(inp.rel, sha, obj)) {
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
        } else if (isDesign(inp.rel, sha, obj)) {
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

/** 本次适用的验收编号。命令行直用时没有 `acceptance`，按传入的设计提取。 */
function resolveScratchAcceptance(classified, { acceptance, subjectId }) {
  if (acceptance.kind === 'none') return resolveApplicableAcceptance({ mode: 'none' });
  if (acceptance.kind === 'bound') return resolveApplicableAcceptance({ mode: 'bound', boundIds: acceptance.ids ?? [], partialInput: true });
  const sources = classified.filter(c => ['.yaml', '.yml', '.json'].includes(c.ext)).map(c => ({ rel: c.rel, sha256: c.sha256, doc: c.parsed, parseError: c.parseError }));
  return resolveApplicableAcceptance({ mode: 'from_sources', subjectId, sources, partialInput: true });
}

function relLinkFrom(storyDir, targetRel) {
  const clean = normPosix(String(targetRel ?? '').split('#', 1)[0]);
  if (!clean) return '';
  const rel = path.posix.relative(storyDir || '.', clean);
  return markdownTarget(rel || path.posix.basename(clean));
}

function buildPrewriteScratchMarkdown(classified, { docRel, outputRoot, external, boundIds }) {
  const storyPath = docRel || (outputRoot ? normPosix(`${outputRoot}/AR/story.md`) : 'AR/story.md');
  const storyDir = path.posix.dirname(storyPath);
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
    ...(boundIds?.length ? [`- 本次绑定的验收编号：${boundIds.map(id => `\`${id}\``).join('、')}`] : []),
    '',
    '## 已传入输入',
    '',
    '| 角色 | 工程相对路径 | SHA-256（前 12 位） |',
    '|---|---|---|',
    ...classified.map(c => `| ${c.role} | \`${c.rel}\` | \`${c.sha256.slice(0, 12)}\` |`),
  ];

  lines.push('', '## 本单外部来源', '');
  if (!external) lines.push('- 本次输入未提供，不回头解析原请求');
  else {
    const row = (label, ref) => { const st = statusOf(ref); return `- ${label}：${st.verified ? `[${ref}](${st.link})` : `\`${ref}\``}（\`${st.label}\`）`; };
    if (external.locator) lines.push(`- 外部单号：\`${external.locator}\``);
    if (external.materialization) lines.push(row('物化清单', external.materialization));
    for (const ms of external.material_sources ?? []) lines.push(row('辅助材料', ms));
    for (const ps of external.publication_sources ?? []) lines.push(row('只供写稿', ps.path ?? ps));
    for (const gap of external.missing_materials ?? []) lines.push(`- 缺件记录：${gap.kind ?? 'unknown'} — ${gap.reason ?? ''}`);
  }

  for (const entry of classified) {
    if (entry.role === 'materialization' && entry.parsed) {
      const mat = entry.parsed;
      lines.push('', `## 物化清单（\`${entry.rel}\`）`, '');
      lines.push(`- blueprint_id: \`${mat.blueprint_id ?? ''}\`，component_id: \`${mat.component_id ?? ''}\`，条目数：${(mat.items ?? []).length}`);
      lines.push('', '| item_id | 原件名与分片 | 版本或摘要 | 相对链接（仅已传入给已核链接） | 状态 |', '|---|---|---|---|---|');
      for (const it of mat.items ?? []) {
        const ref = String(it.source_ref ?? '');
        const st = statusOf(ref);
        const orig = it.origin ?? {};
        const partLabel = orig.part ? `（${orig.part}/${orig.total_parts}）` : '';
        const origLabel = orig.name ? `${orig.name}${partLabel}` : ref;
        const verLabel = [it.source_revision ? `rev=${it.source_revision}` : null, orig.sha256 ? `orig=${String(orig.sha256).slice(0, 19)}` : null, it.source_sha256 ? `read=${String(it.source_sha256).slice(0, 19)}` : null].filter(Boolean).join(' / ');
        const linkCell = st.verified ? `[${origLabel}](${st.link})` : `\`${ref}\`（未传入）`;
        lines.push(`| \`${it.item_id ?? ''}\` | ${origLabel} | ${verLabel} | ${linkCell} | \`${st.label}\` |`);
        for (const img of orig.images ?? []) {
          const ist = statusOf(img.path);
          const ilink = ist.verified ? `[${img.source || img.path}](${ist.link})` : `\`${img.path}\`（未传入）`;
          lines.push(`| \`${it.item_id ?? ''}#img\` | ${img.source || img.path} | \`${String(img.sha256 ?? '').slice(0, 19)}\` | ${ilink} | \`${ist.label}\` |`);
        }
      }
      const shardGroups = new Map();
      for (const it of mat.items ?? []) {
        const orig = it.origin ?? {};
        if (orig.part && orig.total_parts && orig.name) {
          const gKey = `${orig.name}|${orig.sha256 ?? ''}`;
          const grp = shardGroups.get(gKey) ?? { name: orig.name, sha256: orig.sha256 ?? '', total: orig.total_parts, received: [], missing: [] };
          const st = statusOf(String(it.source_ref ?? ''));
          if (st.verified) grp.received.push({ part: orig.part, ref: String(it.source_ref ?? '') });
          else grp.missing.push({ part: orig.part, ref: String(it.source_ref ?? '') });
          shardGroups.set(gKey, grp);
        }
      }
      if (shardGroups.size) {
        lines.push('', '### 分片材料核对（须确认末片再定尾部例外）', '');
        for (const grp of shardGroups.values()) {
          const gotParts = grp.received.map(x => `${x.part}/${grp.total}`).join('、') || '无';
          const missParts = grp.missing.map(x => `${x.part}/${grp.total}（\`${x.ref}\`）`).join('、');
          const tailNote = grp.missing.some(x => x.part === grp.total) ? '；**末片未传入，不得定尾部例外**' : '';
          lines.push(`- \`${grp.name}\`（总 ${grp.total} 片，orig=${String(grp.sha256).slice(0, 19)}）：已传入 [${gotParts}]${missParts ? `；未传入 [${missParts}]（unverified_not_in_input）` : '；全部已传入'}${tailNote}`);
        }
      }
      const standalone = Array.isArray(mat.standalone_images) ? mat.standalone_images : [];
      if (standalone.length) {
        lines.push('', '### 独立图片（`standalone_images`）', '', '| 来源 | 路径与链接 | 摘要 | 状态 |', '|---|---|---|---|');
        for (const img of standalone) {
          const ist = statusOf(img.path);
          const ilink = ist.verified ? `[${img.source || img.path}](${ist.link})` : `\`${img.path}\`（未传入）`;
          lines.push(`| ${img.source || ''} | ${ilink} | \`${String(img.sha256 ?? '').slice(0, 19)}\` | \`${ist.label}\` |`);
        }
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
  return `${lines.join('\n')}\n`;
}

function buildPrecheckScratchJson(classified, docEntry, scope) {
  const files = new Map(classified.map(c => [c.rel, c.bytes])), storyDir = path.posix.dirname(docEntry.rel);
  const accRes = resolveScratchAcceptance(classified, scope), applicableIds = accRes.ids, contract = loadChapterContract();
  // 稿件目录里交来的图和附件就是这次要交付的成果，其余是材料与依据
  const inDelivery = c => within(c.rel, storyDir) && !within(c.rel, `${storyDir}/story-src`) && c !== docEntry;
  const check = checkStoryInMemory({
    storyText: docEntry.bytes.toString('utf8'), storyPath: docEntry.rel, files,
    chapters: contract.chapters, headingCounters: contract.heading_counters, applicableIds,
    resources: classified.filter(inDelivery).map(c => c.rel),
    sources: classified.filter(c => !within(c.rel, storyDir) && ['material', 'image'].includes(c.role)).map(c => c.rel),
  });
  const { numbering } = check;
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
    numbering: {
      changed: numbering.changed,
      changes: numbering.changes,
      updated_links: numbering.updated_links,
      ambiguous_links: numbering.ambiguous_links,
      gaps: numbering.gaps,
      missing_groups: numbering.missing_groups,
    },
    confirm_headings: check.confirm_headings,
    unreferenced_sources: check.described.unreferenced_sources,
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
    const subjectId = payload?.subject_id ?? null, classified = classifyScratchInputs(inputs, { projectRoot, docRel, reqRel, subjectId });
    const docEntry = classified.find(c => c.role === 'story_document') ?? null;

    if (singleOutExt === '.json') {
      if (!docEntry) {
        return waiting(
          'missing_story_document',
          '交前结构自查必须显式传入本次签发正文路径（与签发 document 一致），不按普通文件名猜测正文身份。',
        );
      }
      const report = buildPrecheckScratchJson(classified, docEntry, { acceptance: payload.acceptance ?? { kind: 'from_sources' }, subjectId });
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
    const mdText = buildPrewriteScratchMarkdown(classified, { docRel, outputRoot, external: payload.external_source ?? null, boundIds: payload.acceptance?.kind === 'bound' ? payload.acceptance.ids : [] });
    const mdBuf = Buffer.from(mdText, 'utf8');
    const sha = writeVerifiedBytes(outputs[0].abs, mdBuf);
    observations.push(
      `${outputs[0].rel}：已生成写前相对链接与定位视图（sha256:${sha.slice(0, 16)}，输入 ${classified.length} 份，未传入文件均标 unverified_not_in_input）`,
    );
    return { status: 'success', outputs: [outputs[0].rel], observations };
  }

  // 正文 → 同一正文：一次写入全部确定的节号、图序、图题和文内链接；有定不下来的就一处也不写
  if (inputs.length === 1 && outputs.length === 1 && inputs[0].rel === outputs[0].rel && exts[0] === '.md') {
    const contract = loadChapterContract();
    const done = renumberStory(fs.readFileSync(inputs[0].abs, 'utf8'), { chapters: contract.chapters, headingCounters: contract.heading_counters });
    const open = [...done.gaps.map(g => g.reason), ...done.ambiguous_links.map(l => `第 ${l.line} 行的 #${l.anchor} 对得上多节：${l.candidates.map(c => `第 ${c.line} 行「${c.heading}」`).join('、')}`)];
    if (open.length) return waiting('numbering_undecided', `先改标题或指明目标再整理，正文没有改动：${open.join('；')}`);
    if (done.changed) writeVerifiedBytes(outputs[0].abs, Buffer.from(done.text, 'utf8'));
    return {
      status: 'success', outputs: [outputs[0].rel],
      observations: [done.changed ? `${outputs[0].rel}：已整理 ${done.changes.filter(c => c.error).length} 处编号、图题与文内链接，请再看一遍受影响的段落` : `${outputs[0].rel}：编号已经一致，没有改动`,
        ...done.confirm.map(c => `第 ${c.lines.join('、')} 行${c.reason}`)],
    };
  }

  // 凡输入里有 SVG，先过与收件相同的文本规则，再核 XML 与依赖。任何一件不合格，整次不写
  for (const [i, inp] of inputs.entries()) {
    if (exts[i] !== '.svg') continue;
    const text = checkSvgText(inp.rel, fs.readFileSync(inp.abs, 'utf8'), outputRoot), check = text.problems.length ? text : checkSvgFile(inp.abs);
    if (check.problems?.length || check.ok === false) return waiting('invalid_svg_source', `SVG 安检未通过（${inp.rel}）：${(check.problems ?? ['结构无效']).join('；')}`);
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
  const copies = [];
  for (const [i, inp] of inputs.entries()) {
    const out = outputs[i], bytes = fs.readFileSync(inp.abs), twin = inputs.find((o, k) => exts[k] === '.mmd' && path.parse(o.rel).name === path.parse(inp.rel).name);
    if (exts[i] !== path.extname(out.rel).toLowerCase()) return waiting('extension_mismatch', `原件同字节复制不得改扩展名：${inp.rel} → ${out.rel}`);
    if (!bytes.length) return waiting('empty_input', `输入原件为空文件：${inp.rel}`);
    if (exts[i] === '.svg' && twin) {
      const { bound, current } = svgBinding(bytes.toString('utf8'), fs.readFileSync(twin.abs, 'utf8'));
      if (bound && bound !== current) return waiting('figure_source_mismatch', `${inp.rel} 是照旧图源做的，与同批的 ${twin.rel} 不是一版。请先重做这张图`);
    }
    copies.push({ inp, out, bytes });
  }
  const produced = [];
  for (const { inp, out, bytes } of copies) {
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
