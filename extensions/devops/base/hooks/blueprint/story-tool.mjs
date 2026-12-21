#!/usr/bin/env node
// story.local_tool@1 — 获准写域内的本地图形校验、PNG 离线渲染（通过目标工程或 harness 本地 sharp）与授权原件同字节复制。
import * as fs from 'node:fs';
import * as path from 'node:path';
import { spawnSync } from 'node:child_process';
import { createRequire } from 'node:module';
import { fileURLToPath } from 'node:url';
import { resolveAuthorizedPath, sha256Hex } from '../shared/paths.mjs';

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
