/**
 * 目标仓业务对接脚本（`<ext>/devops/adapters/scripts/`）只读在场检查与唯一用途需求定义。
 *
 * 原则：
 * - 只核对固定路径上的普通文件状态（missing / empty / invalid_type / present），绝不解析 JS 源码猜测行为；
 * - 绝不主动执行未知外部脚本、不要求凭据、不凭文件存在或注释/常量宣称运行契约已验；
 * - 实际渠道行为有效性只能由真实使用入口（init / publish --archive / publish --restore）的当次执行与读回证明；
 * - 未知用途在模块直接调用与 CLI 均显式拒绝，不回退到 general。
 */
import { existsSync, lstatSync, readFileSync } from 'node:fs';
import { join } from 'node:path';

const CHANNEL_FILES = Object.freeze({
  story: 'story.js',
  token: 'token.js',
  archive: 'archive.js',
  restore: 'restore.js',
});

/**
 * 唯一用途需求表（`entries.mjs`、`adapt-scan.mjs` 与本模块共用）：
 * - `general` 仅核基本安装与本项目知识适配，不要求所有本地工程具备外部服务脚本；
 * - `local_story` / `policy` / `validation` / `tools` / `usage` 不依赖外部渠道脚本；
 * - `fetch` / `archive` / `restore` 分别显式声明各自所需的渠道脚本。
 */
export const PURPOSE_REQUIREMENTS = Object.freeze({
  general: Object.freeze({ adapters: Object.freeze([]), bindings: Object.freeze([]) }),
  fetch: Object.freeze({ adapters: Object.freeze(['story', 'token']), bindings: Object.freeze([]) }),
  local_story: Object.freeze({ adapters: Object.freeze([]), bindings: Object.freeze(['story-write-knowledge', 'story-review']) }),
  archive: Object.freeze({
    adapters: Object.freeze(['token', 'archive']),
    bindings: Object.freeze(['story-policy', 'story-write-knowledge', 'story-review', 'story-archive-action']),
  }),
  restore: Object.freeze({ adapters: Object.freeze(['token', 'restore']), bindings: Object.freeze([]) }),
  policy: Object.freeze({ adapters: Object.freeze([]), bindings: Object.freeze(['story-policy']) }),
  validation: Object.freeze({ adapters: Object.freeze([]), bindings: Object.freeze(['story-validation']) }),
  tools: Object.freeze({ adapters: Object.freeze([]), bindings: Object.freeze(['story-local-tool']) }),
  usage: Object.freeze({ adapters: Object.freeze([]), bindings: Object.freeze(['usage-entry']) }),
});

export const VALID_PURPOSES = new Set(Object.keys(PURPOSE_REQUIREMENTS));

export function assertValidPurpose(purpose = 'general') {
  const norm = purpose === undefined || purpose === null ? 'general' : String(purpose).trim();
  if (!VALID_PURPOSES.has(norm)) {
    throw new Error(`不支持的 --purpose「${norm}」：有效值为 ${[...VALID_PURPOSES].join('|')}`);
  }
  return norm;
}

function inspectFilePresence(absPath) {
  if (!existsSync(absPath)) return 'missing';
  try {
    const st = lstatSync(absPath);
    if (st.isSymbolicLink() || !st.isFile()) return 'invalid_type';
    const text = readFileSync(absPath, 'utf8');
    return text.trim().length > 0 ? 'present' : 'empty';
  } catch {
    return 'invalid_type';
  }
}

function evaluatePurposeFiles(purpose, fileStates, scriptsDirRel) {
  const reqKeys = PURPOSE_REQUIREMENTS[purpose].adapters;
  if (!reqKeys.length) {
    return {
      purpose,
      applicable: false,
      status: 'not_required',
      files_ready: true,
      required_files: [],
      missing_files: [],
      empty_files: [],
      invalid_files: [],
      verification: 'not_applicable',
      gaps: [],
      unlock_actions: [],
    };
  }
  const requiredFiles = reqKeys.map(k => CHANNEL_FILES[k]);
  const missingFiles = reqKeys.filter(k => fileStates[k] === 'missing').map(k => CHANNEL_FILES[k]);
  const emptyFiles = reqKeys.filter(k => fileStates[k] === 'empty').map(k => CHANNEL_FILES[k]);
  const invalidFiles = reqKeys.filter(k => fileStates[k] === 'invalid_type').map(k => CHANNEL_FILES[k]);
  const presentCount = reqKeys.filter(k => fileStates[k] === 'present').length;
  const filesReady = presentCount === reqKeys.length;

  let status;
  if (filesReady) status = 'present';
  else if (missingFiles.length === reqKeys.length) status = 'missing';
  else if (invalidFiles.length) status = 'invalid_type';
  else if (presentCount === 0 && emptyFiles.length) status = 'empty';
  else status = 'partial';

  const gaps = [];
  if (missingFiles.length) gaps.push(`缺少 ${missingFiles.map(f => `${scriptsDirRel}/${f}`).join('、')}`);
  if (emptyFiles.length) gaps.push(`空文件 ${emptyFiles.map(f => `${scriptsDirRel}/${f}`).join('、')}`);
  if (invalidFiles.length) gaps.push(`非普通文件（拒绝链接或目录）${invalidFiles.map(f => `${scriptsDirRel}/${f}`).join('、')}`);

  return {
    purpose,
    applicable: true,
    status,
    files_ready: filesReady,
    required_files: requiredFiles,
    missing_files: missingFiles,
    empty_files: emptyFiles,
    invalid_files: invalidFiles,
    verification: 'unverified',
    gaps,
    unlock_actions: gaps.length ? [`按当前环境补齐用途 ${purpose} 所需的非空对接脚本（${scriptsDirRel}/），并通过真实使用入口执行核验`] : [],
  };
}

export function evaluateAdapterContract(ownerDir, extDirRel, { purpose = 'general' } = {}) {
  const normPurpose = assertValidPurpose(purpose);
  const relBase = String(extDirRel ?? 'doc/extensions').replace(/\\/g, '/').replace(/^\/+|\/+$/g, '');
  const scriptsDirRel = `${relBase}/devops/adapters/scripts`;
  const scriptsDirAbs = join(ownerDir, 'adapters', 'scripts');

  const files = {
    story: inspectFilePresence(join(scriptsDirAbs, CHANNEL_FILES.story)),
    token: inspectFilePresence(join(scriptsDirAbs, CHANNEL_FILES.token)),
    archive: inspectFilePresence(join(scriptsDirAbs, CHANNEL_FILES.archive)),
    restore: inspectFilePresence(join(scriptsDirAbs, CHANNEL_FILES.restore)),
  };
  const feedback = inspectFilePresence(join(ownerDir, 'adapters', 'skills', 'feedback', 'SKILL.md')) === 'present';

  const byPurpose = {};
  for (const p of VALID_PURPOSES) {
    byPurpose[p] = evaluatePurposeFiles(p, files, scriptsDirRel);
  }
  const activeEval = byPurpose[normPurpose];

  const advisories = [];
  for (const p of ['fetch', 'archive', 'restore']) {
    const ev = byPurpose[p];
    if (!ev.files_ready) {
      advisories.push({
        purpose: p,
        kind: 'files_incomplete',
        status: ev.status,
        missing_files: ev.missing_files,
        empty_files: ev.empty_files,
        invalid_files: ev.invalid_files,
        verification: 'unverified',
        message: `用途 ${p}：${ev.gaps.join('；')}（渠道运行契约未验）`,
      });
    } else {
      advisories.push({
        purpose: p,
        kind: 'contract_unverified',
        status: 'present',
        verification: 'unverified',
        message: `用途 ${p} 所需脚本（${ev.required_files.join('、')}）已在场，但仅文件存在不能证明运行契约有效；须由真实使用入口的当次执行与同版读回确认`,
      });
    }
  }

  let status;
  if (normPurpose === 'general') {
    if (files.story === 'present' && files.token === 'present') status = 'present';
    else if (Object.values(files).every(s => s === 'missing')) status = 'missing';
    else status = 'partial';
  } else {
    status = activeEval.status;
  }

  return {
    dir: scriptsDirRel,
    purpose: normPurpose,
    status,
    verification: activeEval.verification,
    story: files.story === 'present',
    token: files.token === 'present',
    archive: files.archive === 'present',
    restore: files.restore === 'present',
    feedback,
    files,
    purpose_evaluation: activeEval,
    by_purpose: byPurpose,
    advisories,
    note: '只读检查仅报告固定路径上普通文件的缺失、空或在场状态，不从脚本源码推断契约有效性，也不主动运行外部脚本；渠道实际可用性仅由真实使用入口的当次参数、回执与读回判定。',
  };
}

export function formatAdapterGap(adapterResult, purpose = adapterResult?.purpose ?? 'general') {
  const normPurpose = assertValidPurpose(purpose);
  const ev = adapterResult?.by_purpose?.[normPurpose] ?? adapterResult?.purpose_evaluation;
  if (!ev || !ev.applicable || ev.files_ready) return null;
  return `用途 ${normPurpose} 所需环境对接文件未就位（${ev.status}）：${ev.gaps.join('；')}`;
}
