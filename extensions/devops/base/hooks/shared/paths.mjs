/**
 * 纯基础路径、配置、摘要与授权边界工具 —— 不导入宿主接入层，不按 CU 加载原生模块。
 *
 * 所有路径从 `framework.config.json` 现取，取不到时使用框架默认值。
 * 需要解析 CU 原生身份或单据完整路径集合的调用方，请单向导入 `./feature-paths.mjs`。
 */
import * as crypto from 'node:crypto';
import * as fs from 'node:fs';
import { createRequire } from 'node:module';
import * as path from 'node:path';
import { parseYaml } from './yaml.mjs';

const require = createRequire(import.meta.url);

/** 读实例配置；文件缺失或坏 JSON 都返回 null，由调用方决定降级还是出声。 */
export function readConfig(projectRoot) {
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
export const CU_PREFIX = 'cu-';

/**
 * 普通单（非 `cu-` 施工单位）的物理目录，按目标工程 `framework.config.json > paths.features_dir` 解析。
 * 遇到 `cu-` 施工单位身份直接拒绝，避免纯路径/取材层隐式加载原生宿主模块。
 */
export function plainFeatureRoot(projectRoot, feature) {
  const raw = String(feature ?? '').trim();
  if (!raw || !isValidFeatureId(raw)) {
    throw new Error(`无效普通需求单号「${raw}」`);
  }
  if (raw.startsWith(CU_PREFIX)) {
    throw new Error(`施工单位身份 ${raw} 须经 feature-paths.mjs 按原生身份解析，不能作为普通单路径处理`);
  }
  const rel = readConfig(projectRoot)?.paths?.features_dir;
  const dir = typeof rel === 'string' && rel.trim() ? rel.trim() : 'doc/features';
  return resolveAuthorizedPath(projectRoot, [projectRoot], path.join(projectRoot, ...dir.split(/[\\/]/).filter(Boolean), raw));
}

/** 目录恰好是某张单的单目录或它的收件箱时返回那个单号，更深或需求根以外的目录返回 null。 */
export function ticketOfDir(projectRoot, abs) {
  const home = path.dirname(plainFeatureRoot(projectRoot, 'x'));
  const [id, sub, ...rest] = path.relative(home, path.resolve(abs)).split(path.sep);
  return isValidFeatureId(id) && !id.startsWith(CU_PREFIX) && !rest.length && (!sub || sub === 'inbox') ? id : null;
}

/**
 * 两个定位说的是不是同一张单：单号，或 `local:` 指向的正是它的单目录、收件箱。别的目录和更深的路径都不算。
 * 只认是哪张单，不因此允许联网。
 */
export function sameTicket(projectRoot, a, b) {
  const ticket = (locator) => { const dir = /^local:(.+)$/i.exec(locator ?? '')?.[1]; return dir ? ticketOfDir(projectRoot, path.resolve(projectRoot, dir.trim())) : locator; };
  return Boolean(a) && (a === b || (Boolean(ticket(a)) && ticket(a) === ticket(b)));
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
 * 远端受管范围组合摘要：`SHA256(canonicalJson([documentSha256, normalizedAttachments]))`。没有正文时 `documentSha256` 为 `null`，照样计算。
 */
export function computeRemoteBaselineSha256(documentSha256, attachments) {
  if (documentSha256 !== null && !/^[a-f0-9]{64}$/.test(String(documentSha256))) return null;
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

/** 读一份签入的工程相对文件并核摘要。读不到、经过链接或字节变了时 `reason` 写明原因。 */
export function readSignedFile(projectRoot, relPath, expectedSha = null) {
  const rel = String(relPath ?? '').replace(/\\/g, '/').replace(/^\/+/, '');
  if (!rel) return { ok: false, rel, reason: '空路径' };
  let abs;
  try { abs = resolveAuthorizedPath(projectRoot, [projectRoot], path.resolve(projectRoot, ...rel.split('/'))); } catch (err) { return { ok: false, rel, reason: err.message }; }
  const st = fs.lstatSync(abs, { throwIfNoEntry: false });
  if (!st || st.isSymbolicLink() || !st.isFile()) return { ok: false, rel, reason: '文件不存在或非普通文件' };
  const bytes = fs.readFileSync(abs), sha256 = sha256Hex(bytes);
  if (expectedSha && sha256 !== expectedSha.replace(/^sha256:/, '')) return { ok: false, rel, reason: `文件摘要漂移（期望 ${expectedSha.slice(0, 12)}，实际 ${sha256.slice(0, 12)}）` };
  return { ok: true, rel, abs, bytes, sha256 };
}

/** 合法可续办需求编号：CLI 与原生动作共用。 */
const VALID_FEATURE_ID_RE = /^[A-Za-z0-9][A-Za-z0-9_.-]*$/;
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

/** 企业层以已装插件清单的声明为准：有绑定或索引指向 adapters/ 才算。磁盘上有没有这个目录不作数。 */
export function enterpriseOf(projectRoot) {
  const plugin = path.join(extensionRoot(projectRoot), 'devops');
  const file = path.join(plugin, 'manifest.yaml');
  const text = readTextOrNull(file);
  if (text === null) throw new Error('读不到已安装的插件清单');
  const refs = Object.values(parseYaml(text, { filePath: file, projectRoot }).bindings ?? {})
    .flatMap(b => [b?.ref, ...(Array.isArray(b?.indexes) ? b.indexes.map(i => i?.path) : [])]);
  const declared = refs.some(ref => typeof ref === 'string' && ref.startsWith('adapters/'));
  return { plugin, declared, leftover: !declared && fs.existsSync(path.join(plugin, 'adapters')) };
}

export const LEFTOVER_ENTERPRISE = '发现未随包登记的旧企业文件，没有使用。需要企业能力请安装完整包';

/**
 * 判断单据归属的唯一入口：`system`（带规范单号）/ `local` / `unknown`（企业能力损坏或环境没准备好）。
 * `unknown` 不能当本地单继续，也不能联网；用户明示的本地目录不经这里。
 */
export function sourceOf(projectRoot, locator) {
  const id = String(locator ?? '').trim();
  const local = { kind: 'local', ticket: null };
  if (!id || /^local:/i.test(id) || id.startsWith(CU_PREFIX) || /[\\/\s]/.test(id)) return local;
  const unknown = reason => ({ kind: 'unknown', ticket: null, reason });
  try {
    const { plugin, declared, leftover } = enterpriseOf(projectRoot);
    if (!declared) return leftover ? { ...local, leftover } : local;
    const file = path.join(plugin, 'adapters', 'scripts', 'story.js');
    const text = readTextOrNull(file);
    if (text === null) return unknown('企业对接脚本缺失');
    // 旧版脚本一加载就执行命令并退出进程，宿主又会保留被改写的旧件，所以先看有没有这个导出
    if (!/\bidentify\b/.test(text)) return unknown('企业对接脚本是旧版，没有单号识别');
    const r = require(file).identify(id.replace(/^system:/i, ''));
    if (r?.system === false) return local;
    if (r?.system === true && r.ticket) return { kind: 'system', ticket: r.ticket, relations: r.relations };
    return unknown('企业单号识别返回了无效结果');
  } catch (error) { return unknown(`无法判断单据归属：${error.message}`); }
}

/** 归属判断不了时统一的停等说明。 */
export const enterpriseUnavailable = reason => `企业对接当前不可用（${reason}）。请恢复完整包中的企业文件或本机依赖后继续；材料已在本地时可改用 local:<目录> 或 --source-dir 指明，不经单号识别。`;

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
