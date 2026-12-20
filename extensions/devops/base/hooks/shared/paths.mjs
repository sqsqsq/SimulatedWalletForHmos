/**
 * 路径解析与受控原子读写 —— 扩展根、feature 根（原生身份）、授权路径边界、摘要与原子 JSON 写入。
 *
 * 所有路径从 `framework.config.json` 现取，取不到用框架默认值；**不写死任何工程路径**
 * （硬编码路径会在配置变更时静默失效）。
 */
import * as crypto from 'node:crypto';
import * as fs from 'node:fs';
import * as path from 'node:path';
import { featureDir, featureIdentity } from './framework-access.mjs';

/** 读实例配置；文件缺失或坏 JSON 都返回 null，由调用方决定降级还是出声。 */
function readConfig(projectRoot) {
  try {
    return JSON.parse(fs.readFileSync(path.join(projectRoot, 'framework.config.json'), 'utf-8'));
  } catch {
    return null;
  }
}

/** 扩展根目录（`paths.extension_dir`，默认 `doc/extensions`）。 */
export function extensionRoot(projectRoot) {
  const rel = readConfig(projectRoot)?.paths?.extension_dir ?? 'doc/extensions';
  return path.join(projectRoot, ...String(rel).split(/[\\/]/).filter(Boolean));
}

//: 原生 `feature-identity.js` 的施工单位前缀：只有带它的身份才编码了蓝图与施工单位
const CU_PREFIX = 'cu-';

/**
 * 某个逻辑 Feature 的物理目录。施工单位（`cu-` 前缀）按原生身份解析到它的蓝图下；其余身份在原生规则里是
 * `paths.features_dir` 下的同名目录（`featureRelativePath` 原样返回），直接按配置取，不为此加载原生模块。
 * 施工单位身份认不出时照原生的问题抛错，不回落默认目录。
 */
export function featureRoot(projectRoot, feature) {
  if (!String(feature).startsWith(CU_PREFIX)) {
    const rel = readConfig(projectRoot)?.paths?.features_dir;
    const dir = typeof rel === 'string' && rel.trim() ? rel.trim() : 'doc/features';
    return path.join(projectRoot, ...dir.split(/[\\/]/).filter(Boolean), String(feature));
  }
  const dir = featureDir(projectRoot, feature);
  if (!dir) {
    const why = featureIdentity(projectRoot, feature).issues?.map(i => i.message).join('；');
    throw new Error(`Feature ${feature} 的原生身份认不出${why ? `（${why}）` : ''}`);
  }
  return dir;
}

/** 相对仓库根的展示路径（报错文案里用，跨平台统一正斜杠）。 */
export function relDisplay(projectRoot, abs) {
  return path.relative(projectRoot, abs).replace(/\\/g, '/');
}

/** 读文本；不存在返回 null（调用方判断该降级还是该出声）。 */
export function readTextOrNull(abs) {
  try {
    return fs.readFileSync(abs, 'utf-8');
  } catch {
    return null;
  }
}

/** 读一份 JSON。读不出、解析不动都当作「没有」——调用方据此走缺省路径。 */
export function readJsonOrNull(abs) {
  const raw = readTextOrNull(abs);
  if (raw === null) return null;
  try {
    return JSON.parse(raw.replace(/^\ufeff/, ''));
  } catch {
    return null;
  }
}

export function lines(text) {
  return String(text ?? '').split(/\r?\n/);
}

/** SHA-256 小写 64 位十六进制摘要。 */
export function sha256Hex(bufOrText) {
  return crypto.createHash('sha256').update(bufOrText).digest('hex');
}

/** 键序确定性的 JSON 序列化（用于摘要与幂等比对）。 */
export function canonicalJson(value) {
  if (Array.isArray(value)) return `[${value.map(canonicalJson).join(',')}]`;
  if (value && typeof value === 'object') {
    return `{${Object.keys(value).sort().map(k => `${JSON.stringify(k)}:${canonicalJson(value[k])}`).join(',')}}`;
  }
  return JSON.stringify(value);
}

/** 规范化远端受管附件列表：去重、校验名称与 64 位小写 hex 摘要，并按 remote_name 字典序排序。 */
export function normalizeRemoteAttachments(attachments) {
  if (!Array.isArray(attachments)) return null;
  const seen = new Set();
  const normalized = [];
  for (const entry of attachments) {
    const name = typeof entry?.remote_name === 'string' ? entry.remote_name.trim() : '';
    const sha = typeof entry?.sha256 === 'string' ? entry.sha256 : '';
    if (!name || !/^[a-f0-9]{64}$/.test(sha) || seen.has(name)) return null;
    seen.add(name);
    normalized.push({ remote_name: name, sha256: sha });
  }
  normalized.sort((a, b) => (a.remote_name < b.remote_name ? -1 : a.remote_name > b.remote_name ? 1 : 0));
  return normalized;
}

/**
 * 与 Maison 3.1.0 候选（design-publication.ts:555）及 S13 共用的远端受管范围组合摘要：
 * `SHA256(stableStringify([documentSha256, normalizedAttachments]))`。
 */
export function computeRemoteBaselineSha256(documentSha256, attachments) {
  if (typeof documentSha256 !== 'string' || !/^[a-f0-9]{64}$/.test(documentSha256)) return null;
  const normalized = normalizeRemoteAttachments(attachments);
  if (!normalized) return null;
  return sha256Hex(canonicalJson([documentSha256, normalized]));
}

/** 将尚未存在的目标路径解析到最深已存在祖先的真实物理路径再拼接余下片段（防止符号链接/junction 逃逸）。 */
function realResolvedPath(absTarget) {
  const resolved = path.resolve(absTarget);
  const missing = [];
  let cur = resolved;
  while (!fs.existsSync(cur)) {
    const parent = path.dirname(cur);
    if (parent === cur) break;
    missing.unshift(path.basename(cur));
    cur = parent;
  }
  const baseReal = fs.existsSync(cur) ? fs.realpathSync(cur) : cur;
  return missing.length ? path.join(baseReal, ...missing) : baseReal;
}

function isWithinDir(parentReal, childReal) {
  const norm = p => (process.platform === 'win32' ? p.toLowerCase() : p);
  const rel = path.relative(norm(parentReal), norm(childReal));
  return rel === '' || (!rel.startsWith('..') && !path.isAbsolute(rel));
}

/**
 * 将 `target` 解析为真实物理路径，并强制核验其落在 `allowedRoots` 授权目录边界内。
 * 任一路径段含符号链接逃逸、相对穿越（`..`）或落出授权根一律抛错拒绝。
 */
export function resolveAuthorizedPath(root, allowedRoots, target) {
  const base = path.resolve(root || '.');
  const roots = (Array.isArray(allowedRoots) ? allowedRoots : [allowedRoots])
    .filter(Boolean)
    .map(r => realResolvedPath(path.isAbsolute(String(r)) ? String(r) : path.resolve(base, String(r))));
  if (!roots.length) throw new Error('resolveAuthorizedPath 缺少授权目录边界 allowedRoots');
  const rawTarget = String(target ?? '').trim();
  if (!rawTarget) throw new Error('目标路径为空，拒绝解析');
  const candidate = path.isAbsolute(rawTarget) ? path.resolve(rawTarget) : path.resolve(base, rawTarget);
  const realTarget = realResolvedPath(candidate);
  if (!roots.some(r => isWithinDir(r, realTarget))) {
    throw new Error(`路径越出授权范围：${relDisplay(base, candidate)} 不在授权目录内`);
  }
  return realTarget;
}

/** 合法可续办需求编号：CLI 与原生动作共用。 */
export const VALID_FEATURE_ID_RE = /^[A-Za-z0-9][A-Za-z0-9_.-]*$/;
export const isValidFeatureId = id => typeof id === 'string' && VALID_FEATURE_ID_RE.test(id);

/** 统一文本可读性判断：严格 UTF-8 解码且不含 NUL 字节，避免把二进制文件误当文本预览或导入。 */
export function isReadableUtf8Text(buf) {
  if (!Buffer.isBuffer(buf)) return false;
  if (buf.includes(0)) return false;
  try {
    new TextDecoder('utf-8', { fatal: true }).decode(buf);
    return true;
  } catch {
    return false;
  }
}

/** 取材、成文和渠道共用系统单身份。显式本地来源由取材入口优先处理。 */
export const isSystemRequirement = id => typeof id === 'string' && /^AR[A-Za-z0-9._-]*$/.test(id);

/**
 * 解析本次实际业务根与读写边界：将实际业务根（受管 `output_root` / `material_dir` 或独立 Feature 目录）与原单号分开。
 * 直接微型单可落在请求报告下，不强拼 Feature 目录；所有结果均经 `resolveAuthorizedPath` 校验防逃逸。
 */
export function resolveBusinessRoot(projectRoot, { feature = null, outputRoot = null, materialDir = null, allowedRoots = null } = {}) {
  const root = path.resolve(projectRoot || '.');
  const bounds = allowedRoots?.length ? allowedRoots : [root];
  if (materialDir) {
    const abs = resolveAuthorizedPath(root, bounds, materialDir);
    return { root, kind: 'material_dir', feature: feature || null, businessRoot: abs, businessRel: relDisplay(root, abs) };
  }
  if (outputRoot) {
    const abs = resolveAuthorizedPath(root, bounds, outputRoot);
    return { root, kind: 'output_root', feature: feature || null, businessRoot: abs, businessRel: relDisplay(root, abs) };
  }
  if (!isValidFeatureId(feature)) {
    throw new Error(`无效需求编号「${feature ?? ''}」：请提供合法单号或显式 outputRoot / materialDir`);
  }
  const abs = resolveAuthorizedPath(root, bounds, featureRoot(root, feature));
  return { root, kind: 'feature', feature, businessRoot: abs, businessRel: relDisplay(root, abs) };
}

/**
 * 解析 `story-cli init` 的来源与批次目标：区分可续办单号、显式 `--source-dir` 与仅目录取件（支持含空格目录）。
 * 目录名不能直接作单号且未提供 `--out` 时，在写前报错并给出可用 `--source-dir` 命令，不伪造虚假可续办单号。
 */
export function resolveInitTarget(projectRoot, { locator = '', sourceDir = null, outDir = null } = {}) {
  const root = path.resolve(projectRoot || '.');
  const rawLocator = String(locator ?? '').trim();
  const rawSourceDir = sourceDir ? String(sourceDir).trim() : null;
  const rawOutDir = outDir ? String(outDir).trim() : null;
  if (!rawLocator && !rawSourceDir) {
    throw new Error('请指定需求编号或现有本地材料目录');
  }
  const looksLikePath = Boolean(rawLocator && (/[\\/]/.test(rawLocator) || /\s/.test(rawLocator)));
  const existingLocal = Boolean(rawLocator && !isSystemRequirement(rawLocator) && fs.existsSync(path.resolve(root, rawLocator)));
  const effectiveSourceDir = rawSourceDir || ((looksLikePath || existingLocal) ? rawLocator : null);
  const directoryOnly = Boolean(effectiveSourceDir && !rawSourceDir);

  let feature = null;
  if (!directoryOnly) {
    if (!isValidFeatureId(rawLocator)) {
      throw new Error(`无效需求编号「${rawLocator}」：请使用字母数字开头的单号（可含 _ . -），如：story-cli init <单号> --source-dir "${effectiveSourceDir || rawLocator}"`);
    }
    feature = rawLocator;
  } else {
    const base = path.basename(path.resolve(root, effectiveSourceDir));
    if (isValidFeatureId(base)) {
      feature = base;
    } else if (!rawOutDir) {
      throw new Error(
        `目录名「${base}」不能直接作为可续办单号，请指定显式单号并配合 --source-dir（例如：story-cli init <单号> --source-dir "${effectiveSourceDir}"），或通过 --out <批次目录> 指定仅目录取件落点`,
      );
    }
  }

  const resolvedSourceAbs = effectiveSourceDir ? resolveAuthorizedPath(root, [root], effectiveSourceDir) : null;
  const stamp = new Date().toISOString().replace(/[:.]/g, '-');
  let destAbs;
  if (rawOutDir) {
    destAbs = resolveAuthorizedPath(root, [root], rawOutDir);
  } else {
    const home = resolveProjectPaths(root, feature).featureRoot;
    destAbs = resolveAuthorizedPath(root, [root], path.join(home, 'materials', `batch-${stamp}`));
  }
  return {
    root,
    locator: rawLocator || effectiveSourceDir,
    feature,
    resumableFeature: feature,
    directoryOnly,
    kind: resolvedSourceAbs ? 'local' : 'auto',
    sourceDir: resolvedSourceAbs,
    destDir: destAbs,
  };
}

/** 按目标工程 `framework.config.json` 解析需求/Story 常用路径集合（不含写副作用）。 */
export function resolveProjectPaths(projectRoot, feature, { outputRoot = null } = {}) {
  const root = path.resolve(projectRoot || '.');
  let featuresDir = 'doc/features', extensionDir = 'doc/extensions', configError = null;
  const cfgPath = path.join(root, 'framework.config.json');
  if (fs.existsSync(cfgPath)) {
    try {
      const cfg = JSON.parse(fs.readFileSync(cfgPath, 'utf8'));
      const clean = s => s.trim().replace(/\\/g, '/').replace(/^\/+|\/+$/g, '');
      if (typeof cfg?.paths?.features_dir === 'string' && cfg.paths.features_dir.trim()) featuresDir = clean(cfg.paths.features_dir);
      if (typeof cfg?.paths?.extension_dir === 'string' && cfg.paths.extension_dir.trim()) extensionDir = clean(cfg.paths.extension_dir);
    } catch (e) {
      configError = String(e?.message ?? e);
    }
  }
  const featDir = outputRoot
    ? resolveAuthorizedPath(root, [root], outputRoot)
    : path.join(root, ...`${featuresDir}/${feature}`.split('/'));
  const fRel = outputRoot ? relDisplay(root, featDir) : `${featuresDir}/${feature}`;
  const srcDir = path.join(featDir, 'AR', 'story-src');
  return {
    root, feature, source: isSystemRequirement(feature) ? 'system' : 'local', featuresDir, extensionDir,
    cliCommand: `node ${extensionDir}/devops/base/skills/story/scripts/core/story-cli.mjs`,
    configError, featureRel: fRel, featureRoot: featDir, outputRoot: featDir, srcDir,
    inboxDir: path.join(featDir, 'inbox'), inboxReadmePath: path.join(featDir, 'inbox', 'README.md'),
    legacyFlowPath: path.join(srcDir, 'story-flow.json'), legacyFlowRel: `${fRel}/AR/story-src/story-flow.json`,
    materialsPath: path.join(srcDir, 'materials.json'), materialsRel: `${fRel}/AR/story-src/materials.json`,
    fetchedPath: path.join(srcDir, 'fetched.json'), fetchedRel: `${fRel}/AR/story-src/fetched.json`,
    materializationPath: path.join(featDir, 'blueprint', 'requirement-source-materialization.json'),
    blueprintPath: path.join(featDir, 'blueprint', 'component-blueprint.yaml'),
    reviewProjectionPath: path.join(featDir, 'blueprint', 'component-blueprint.review.md'),
    storyPath: path.join(featDir, 'AR', 'story.md'), publishPath: path.join(srcDir, 'publish.json'),
  };
}

/** 原子写入 JSON；提供 `allowedRoots` 时写前经 `resolveAuthorizedPath` 强制校验落点边界。 */
export function atomicWriteJson(filePath, doc, opts = null) {
  const target = opts?.allowedRoots
    ? resolveAuthorizedPath(opts.root ?? path.dirname(filePath), opts.allowedRoots, filePath)
    : path.resolve(filePath);
  fs.mkdirSync(path.dirname(target), { recursive: true });
  const tmp = path.join(path.dirname(target), `.${path.basename(target)}.${process.pid}.${Date.now()}.tmp`);
  let fd = null;
  try {
    fd = fs.openSync(tmp, 'wx');
    fs.writeSync(fd, `${JSON.stringify(doc, null, 2)}\n`, null, 'utf8');
    fs.fsyncSync(fd);
    fs.closeSync(fd);
    fd = null;
    fs.renameSync(tmp, target);
  } finally {
    if (fd !== null) try { fs.closeSync(fd); } catch {}
    try { if (fs.existsSync(tmp)) fs.unlinkSync(tmp); } catch {}
  }
}
