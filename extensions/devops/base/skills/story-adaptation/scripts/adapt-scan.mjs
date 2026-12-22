#!/usr/bin/env node
/**
 * story adapt —— 在已通过 Framework 原生安装 `<ext>/devops/` 的业务工程内完成知识适配、校验与游标记录。
 *
 * 所有权由目录表达：
 *   `<ext>/devops/base/`                   通用机制包（由 Framework 原生 `extension.ts install` 管理）
 *   `<ext>/devops/adapters/scripts/`       业务侧需求系统对接脚本，固定入口 `story.js`、`token.js`（脚本不覆盖）
 *   `<ext>/devops/adapters/skills/`        业务侧可选环境技能（如 `feedback/SKILL.md`，缺件不阻塞适配）
 *   `<ext>/devops/knowledge/manifest.yaml` 业务知识登记、启停/顺序、游标 `adapted_for` 与 `reviewed_knowledge_digest`，归目标
 *   `<ext>/devops/.adapt/`                 本机临时工作目录（仅显式适配写入时按需创建并自带 `.gitignore=*`，不入 Git）
 *
 * 用法：node <ext>/devops/base/skills/story-adaptation/scripts/adapt-scan.mjs --apply|--check|--mark-adapted|--status [--target <工程根>]
 * 退出：0 通过 / 1 核对不符或写锁/变更中止 / 2 参数、布局或前置错误
 */
import { spawnSync } from 'node:child_process';
import { createHash } from 'node:crypto';
import {
  closeSync, existsSync, fsyncSync, linkSync, lstatSync, mkdirSync, openSync, readdirSync, readFileSync, realpathSync, renameSync, rmdirSync, rmSync, writeSync,
} from 'node:fs';
import { basename, dirname, join, relative, resolve, sep } from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';
import { evaluateDevopsEntries, readAdaptation, VALID_PURPOSES } from './entries.mjs';
import { parseYaml } from '../../../hooks/shared/yaml.mjs';
import { BIZ_KNOWLEDGE_MANIFEST, parseBizKnowledgeManifest, parsePackageVersion } from '../../../hooks/shared/knowledge.mjs';

const shellArg = s => (process.platform === 'win32'
  ? `"${String(s).replace(/"/g, '\\"')}"`
  : `'${String(s).replace(/'/g, "'\\''")}'`);

const MODES = ['--apply', '--check', '--mark-adapted', '--status'];
const RETIRED_FLAGS = ['--prepare-init', '--check-base', '--source-base', '--package'];
const ADAPTER_SCRIPTS = 'adapters/scripts';
const ADAPTER_FEEDBACK = 'adapters/skills/feedback/SKILL.md';
const KNOWLEDGE = 'knowledge';
const DIGEST_RE = /^sha256:[a-f0-9]{16}$/;
const REVIEW_DIMENSIONS = ['granularity', 'fact_use', 'duplication', 'coding_boundary'];
const REVIEW_VERDICTS = ['PASS', 'WARN', 'FAIL', 'UNKNOWN', 'SKIP'];
const KNOWLEDGE_FORMS = { facts: ['facets', 'halves'], constraints: ['entries'], patterns: ['halves'] };

const argv = process.argv.slice(2);
const mode = MODES.find(m => argv.includes(m));
const opt = (k) => { const i = argv.indexOf(k); return i >= 0 ? argv[i + 1] : null; };
const rawPurpose = opt('--purpose');
const PURPOSE = rawPurpose === null ? 'general' : String(rawPurpose).trim();
const die = (msg, code = 2, category = 'input') => {
  if (mode === '--status') console.log(JSON.stringify({ mode: 'status', error: { category, message: msg } }));
  else console.error(`[adapt-scan] ${msg}`);
  process.exit(code);
};

const retiredHit = RETIRED_FLAGS.find(f => argv.includes(f));
if (retiredHit) {
  die(`不支持参数 ${retiredHit}：插件安装与升级由 Framework 原生 extension.ts install 承担，本脚本仅支持 --apply / --check / --mark-adapted / --status。目标零写入`, 2, 'retired');
}
if (!mode) die(`缺模式：${MODES.join(' | ')}`);
if (!VALID_PURPOSES.has(PURPOSE)) {
  die(`不支持的 --purpose「${PURPOSE}」：有效值为 ${[...VALID_PURPOSES].join('|')}`, 2, 'input');
}

const read = f => readFileSync(f, 'utf8');
const rel = (base, f) => relative(base, f).split(sep).join('/');
const lf = s => String(s ?? '').replace(/\r\n/g, '\n');
const sha256Buf = buf => createHash('sha256').update(buf).digest('hex');

function findRoot(from) {
  for (let d = resolve(from); ; d = dirname(d)) {
    if (existsSync(join(d, 'framework.config.json'))) return d;
    if (d === dirname(d)) return null;
  }
}

function config(root) {
  const f = join(root, 'framework.config.json');
  try {
    return JSON.parse(read(f));
  } catch (e) {
    return die(`${f} 读不出（${e.message}）：扩展落点与需求目录都从它取`, 2, 'config');
  }
}
const extDir = root => config(root)?.paths?.extension_dir || 'doc/extensions';

function walk(dir, base = dir, skip = new Set(), all = false) {
  if (!existsSync(dir)) return [];
  return readdirSync(dir, { withFileTypes: true }).flatMap((e) => {
    const f = join(dir, e.name), r = rel(base, f);
    if (skip.has(r)) return [];
    if (e.isDirectory()) return !all && (e.name === '__pycache__' || e.name.startsWith('.')) ? [] : walk(f, base, skip, all);
    return [r];
  });
}

function yamlStr(value) {
  const s = String(value);
  return /^[A-Za-z0-9_./-]+$/.test(s) && !['true', 'false', 'null'].includes(s) ? s : JSON.stringify(s);
}

function manifestValue(manifestText, key) {
  try {
    const v = parseYaml(manifestText)?.[key];
    return typeof v === 'string' ? v : null;
  } catch {
    return null;
  }
}

function git(root, args) {
  const r = spawnSync('git', ['-C', root, '-c', 'core.quotepath=false', ...args], { encoding: 'utf8' });
  return { ok: r.status === 0, out: r.stdout || '', err: (r.stderr || '').trim() };
}

function repoInfo(root) {
  const r = git(root, ['rev-parse', '--show-toplevel']);
  if (!r.ok) return { ok: false, gitTop: null, prefix: '' };
  const gitTop = resolve(r.out.trim());
  const p = rel(gitTop, resolve(root));
  if (p.startsWith('..')) return { ok: false, gitTop: null, prefix: '' };
  return { ok: true, gitTop, prefix: p === '.' ? '' : p };
}

const SCRIPT_BASE = resolve(dirname(fileURLToPath(import.meta.url)), '..', '..', '..');
const TARGET = opt('--target') ? findRoot(opt('--target')) : findRoot(SCRIPT_BASE);
if (!TARGET) {
  die(`找不到业务工程根（向上未找到 framework.config.json）：${opt('--target') ?? SCRIPT_BASE}；请先接入 framework 并安装正式插件`, 2, 'config');
}
const TDIR = join(TARGET, ...extDir(TARGET).split('/'));
const devopsManifest = join(TDIR, 'devops', 'manifest.yaml');
const tgtManifest = join(TDIR, 'manifest.yaml');
const BASE_DIR = opt('--target')
  ? (existsSync(join(TDIR, 'devops', 'base')) ? join(TDIR, 'devops', 'base') : SCRIPT_BASE)
  : SCRIPT_BASE;

const harness = join(TARGET, 'framework', 'harness');
const yamlPkg = join(harness, 'node_modules', 'yaml');
if (!existsSync(join(harness, 'package.json'))) {
  console.error(`[adapt-scan] 目标还没有 ${relative(TARGET, harness)}：扩展的门禁要在接入 framework 并装好 harness 依赖之后才能跑`);
} else if (!existsSync(yamlPkg)) {
  die(`目标的 framework harness 还没装依赖（缺 ${relative(TARGET, yamlPkg)}）：先在目标里跑 \`cd framework/harness && npm install\`，再 --apply / --check`, 2, 'dependency');
}

if (!existsSync(devopsManifest)) {
  die(`目标缺少插件清单 ${extDir(TARGET)}/devops/manifest.yaml：请先通过 Framework 原生 extension.ts install 安装正式 devops 插件。目标零写入`, 2, 'layout');
}
const PKG_MANIFEST_TEXT = read(devopsManifest);
const PKG_DOC = (() => {
  try {
    const doc = parseYaml(PKG_MANIFEST_TEXT);
    if (!doc || typeof doc !== 'object' || doc.kind !== 'plugin') {
      throw new Error('devops/manifest.yaml 必须声明 kind: plugin');
    }
    const skills = doc.provides?.skills;
    if (!skills || typeof skills !== 'object' || Array.isArray(skills)) {
      throw new Error('provides.skills 必须是 Skill ID 到包内 SKILL.md 的映射');
    }
    return doc;
  } catch (e) {
    return die(`插件清单 ${devopsManifest} 不合法（${e.message}）：目标零写入`, 2, 'package');
  }
})();
if (existsSync(tgtManifest) && manifestValue(read(tgtManifest), 'kind') !== 'host') {
  die(`目标根清单 ${extDir(TARGET)}/manifest.yaml 缺少合法的 kind: host 声明：请清理无效根清单并由 Framework 原生 extension.ts install 安装。目标零写入`, 2, 'layout');
}

const PKG_VERSION = String(PKG_DOC.version ?? '');
if (!parsePackageVersion(PKG_VERSION)) {
  die(`插件清单 version 非法（须为数字版本或 -rc.N，如 1.0.0、1.0.0-rc.1）：${JSON.stringify(PKG_VERSION)}（${devopsManifest}）`, 2, 'package');
}
const OWNER_DIR = join(TDIR, 'devops');
const BIZ_MANIFEST = join(TDIR, ...BIZ_KNOWLEDGE_MANIFEST.split('/'));
const REVIEW_REL = 'devops/.adapt/knowledge-review.md';
const MANIFEST_LOCK = join(TDIR, 'devops', '.adapt', '.knowledge-manifest.lock');
const USAGE = JSON.parse(read(join(BASE_DIR, 'skills', 'story', 'contracts', 'usage.json')));
function targetAdaptation() {
  return readAdaptation(TARGET, TDIR, BIZ_MANIFEST);
}

function blockedByGitignore(root, relPath) {
  const r = git(root, ['check-ignore', '-v', '--no-index', relPath]);
  const rule = r.ok ? r.out.trim().split('\t')[0] : '';
  return rule.split(':').slice(2).join(':').startsWith('!') ? '' : rule;
}
const usageBlockedBy = root => blockedByGitignore(root, USAGE.record);

async function usageWriter(baseRootDir, action) {
  const coreUsage = join(baseRootDir, 'skills', 'story', 'scripts', 'core', 'usage.mjs');
  if (!existsSync(coreUsage)) return { ok: false, errors: [`没有使用记录模块 ${relative(TARGET, coreUsage)}`] };
  try {
    return (await import(pathToFileURL(coreUsage).href)).usageLedger(TARGET, action);
  } catch (e) {
    return { ok: false, errors: [`使用记录模块加载失败（${e?.message ?? e}）`] };
  }
}

async function ensureUsage() {
  const inspected = await usageWriter(BASE_DIR, 'inspect');
  const r = inspected.ok ? { ok: true, changed: false, errors: [] } : await usageWriter(BASE_DIR, 'ensure');
  const still = usageBlockedBy(TARGET);
  const lines = [];
  if (r.ok) {
    lines.push(r.changed
      ? `[adapt-scan] 已建立使用记录 ${USAGE.record}（schema ${USAGE.schema}，还没有需求）：它归目标，与这次升级改动一起提交`
      : `[adapt-scan] 使用记录 ${USAGE.record} 已在且合法，保留未动`);
  } else {
    lines.push(`[adapt-scan] 使用记录 ${USAGE.record} 没有建立（${(r.errors ?? []).join('；')}）。机制文件已按上面写完，不用重跑 --apply；`
      + '修好原因后只补这一份（下面一行原样复制，在哪个目录跑都行），补完再跑 --check：');
    lines.push(`  node ${shellArg(join(BASE_DIR, 'skills', 'story', 'scripts', 'core', 'usage.mjs'))}`
      + ` --ensure --project-root ${shellArg(TARGET)}`);
  }
  if (still) {
    lines.push(`[adapt-scan] 使用记录 ${USAGE.record} 被项目忽略规则挡住（冲突来源：${still}），影响：使用记录无法随普通 git add 入库；脚本不改写目标根 .gitignore 也不擅自追加反向规则，请由项目规则负责方调整后重跑 --check`);
  }
  return { ok: r.ok && !still, lines };
}

function inspectAdapterScript(absPath) {
  const st = lstatSync(absPath, { throwIfNoEntry: false });
  if (!st || st.isSymbolicLink() || !st.isFile()) return { exists: false, non_empty: false, text: null };
  const txt = read(absPath);
  return { exists: true, non_empty: txt.trim().length > 0, text: txt };
}

function adaptersStatus() {
  const ownScripts = join(OWNER_DIR, ...ADAPTER_SCRIPTS.split('/'));
  const storyFile = inspectAdapterScript(join(ownScripts, 'story.js'));
  const tokenFile = inspectAdapterScript(join(ownScripts, 'token.js'));
  const archiveFile = inspectAdapterScript(join(ownScripts, 'archive.js'));
  const restoreFile = inspectAdapterScript(join(ownScripts, 'restore.js'));
  const feedbackFile = inspectAdapterScript(join(OWNER_DIR, ...ADAPTER_FEEDBACK.split('/')));

  const contractIssues = [];
  let fetchCap = 'missing';
  if (storyFile.exists) {
    if (!storyFile.non_empty) {
      fetchCap = 'empty';
      contractIssues.push('story.js 为空脚本，不能承担取材入口');
    } else if (/--batch-dir/.test(storyFile.text) && !/usageError\(['"]缺\s*mcp-token['"]\)/.test(storyFile.text)) {
      fetchCap = 'static_contract_ok';
    } else if (/缺\s*mcp-token|fetchUpstream/.test(storyFile.text) && /--out/.test(storyFile.text) && !/--batch-dir/.test(storyFile.text)) {
      fetchCap = 'incompatible';
      contractIssues.push('story.js 仅支持旧 --out 或要求命令行位置凭据，缺少 fetch --batch-dir 协议支持');
    } else {
      fetchCap = 'presence_only';
    }
  }

  let credCap = 'missing';
  if (tokenFile.exists) {
    if (!tokenFile.non_empty) {
      credCap = 'empty';
      contractIssues.push('token.js 为空脚本，无法提供凭据入口');
    } else {
      credCap = 'present';
    }
  }

  let archiveCap = 'missing';
  if (archiveFile.exists) {
    if (!archiveFile.non_empty) {
      archiveCap = 'empty';
      contractIssues.push('archive.js 为空脚本，缺少 archiveOne 实现');
    } else if (/\barchiveOne\b/.test(archiveFile.text)) {
      archiveCap = 'static_contract_ok';
    } else if (/module\.exports/.test(archiveFile.text)) {
      archiveCap = 'incompatible';
      contractIssues.push('archive.js 未导出 archiveOne 契约入口');
    } else {
      archiveCap = 'presence_only';
    }
  }

  let restoreCap = 'missing';
  if (restoreFile.exists) {
    if (!restoreFile.non_empty) {
      restoreCap = 'empty';
      contractIssues.push('restore.js 为空脚本，缺少 restoreFromArchive 实现');
    } else if (/\brestoreFromArchive\b/.test(restoreFile.text)) {
      restoreCap = 'static_contract_ok';
    } else if (/module\.exports|\brestoreOne\b/.test(restoreFile.text)) {
      restoreCap = 'incompatible';
      contractIssues.push('restore.js 未导出 restoreFromArchive 契约入口');
    } else {
      restoreCap = 'presence_only';
    }
  }

  const story = storyFile.non_empty;
  const token = tokenFile.non_empty;
  const feedback = feedbackFile.non_empty;
  let status;
  if (!storyFile.exists && !tokenFile.exists) status = 'missing';
  else if (!story || !token) status = 'partial';
  else if (contractIssues.length) status = 'incompatible';
  else status = 'present';

  return {
    dir: `${extDir(TARGET)}/devops/${ADAPTER_SCRIPTS}`,
    story,
    token,
    feedback,
    status,
    verified_live: false,
    files: {
      story: { exists: storyFile.exists, non_empty: storyFile.non_empty },
      token: { exists: tokenFile.exists, non_empty: tokenFile.non_empty },
      archive: { exists: archiveFile.exists, non_empty: archiveFile.non_empty },
      restore: { exists: restoreFile.exists, non_empty: restoreFile.non_empty },
      feedback: { exists: feedbackFile.exists, non_empty: feedbackFile.non_empty },
    },
    capabilities: { fetch: fetchCap, credentials: credCap, archive: archiveCap, restore: restoreCap },
    contract_issues: contractIssues,
    note: status === 'present'
      ? (fetchCap === 'static_contract_ok'
        ? '已核对接脚本存在、非空且静态入口与当前协议相容；未执行真实远端读写验证'
        : '仅核对接脚本存在且非空，未核远端真实运行回件')
      : null,
  };
}

function adapterGap(ad = adaptersStatus(), purpose = PURPOSE) {
  const gaps = [];
  if (!ad.story || !ad.token) {
    const miss = [
      !ad.files?.story?.exists ? '缺 story.js' : (!ad.story ? 'story.js 为空' : null),
      !ad.files?.token?.exists ? '缺 token.js' : (!ad.token ? 'token.js 为空' : null),
    ].filter(Boolean);
    gaps.push(`对接层未就位（${ad.status}，${ad.dir}：${miss.join('、')}）——补齐对接文件并核验`);
  }
  if (ad.contract_issues?.length) {
    gaps.push(`对接合同不兼容（${ad.dir}）：${ad.contract_issues.join('；')}——按当前协议补齐对应入口后再核验`);
  }
  if (purpose === 'archive' && ad.capabilities?.archive !== 'static_contract_ok') {
    gaps.push(`归档用途需要有效的 archive.js（导出 archiveOne），当前状态：${ad.capabilities?.archive ?? 'missing'}`);
  }
  return gaps.length ? gaps.join('；') : null;
}

function knowledgeDigest(entries) {
  const h = createHash('sha256');
  h.update('s40-knowledge-digest-v1\0');
  for (const e of entries) {
    const norm = e.path ?? e.file;
    const enabled = Boolean(e.enabled);
    h.update(`${enabled ? '1' : '0'}:${norm}\0`);
    if (enabled) {
      const abs = join(TDIR, ...(e.file ?? norm).split('/'));
      h.update(existsSync(abs) ? lf(read(abs)) : '').update('\0');
    }
  }
  return `sha256:${h.digest('hex').slice(0, 16)}`;
}

async function validateReviewContent(content, digest, files) {
  const { parseYaml: parse } = await import(pathToFileURL(join(BASE_DIR, 'hooks', 'shared', 'yaml.mjs')).href);
  const blocks = [...content.matchAll(/```ya?ml\r?\n([\s\S]*?)```/g)].map((m) => {
    try { return parse(m[1])?.knowledge_review; } catch { return undefined; }
  }).filter(Boolean);
  if (blocks.length !== 1) return { status: 'invalid', problems: [`证据块要恰好一个 \`knowledge_review:\` YAML 块（现在 ${blocks.length} 个）`] };
  const r = blocks[0];
  if (typeof r.digest !== 'string' || !DIGEST_RE.test(r.digest)) {
    return { status: 'invalid', problems: [`报告的 digest「${r.digest ?? '（没写）'}」不合法，须为 sha256:<16位小写十六进制>`] };
  }
  if (r.digest !== digest) {
    return { status: 'stale', reportDigest: r.digest, problems: [`报告审的是 ${r.digest}，当前知识是 ${digest}：知识或激活清单改过，对受影响的知识重审`] };
  }
  const problems = [];
  if (!Array.isArray(r.files)) problems.push('`files` 必须是列表（空知识清单时写 `files: []`）');
  const listed = Array.isArray(r.files) ? r.files.map(x => String(x?.path ?? '')) : [];
  const twice = [...new Set(listed.filter((f, i) => listed.indexOf(f) !== i))];
  if (twice.length) problems.push(`同一份知识写了多项：${twice.join('、')}——一份一项，不让后一项盖住前一项`);
  const extra = listed.filter(f => !files.includes(f));
  if (extra.length) problems.push(`报告里有激活清单之外的条目：${extra.join('、')}`);
  for (const f of files) {
    const rows = (Array.isArray(r.files) ? r.files : []).filter(x => String(x?.path ?? '') === f);
    if (!rows.length) { problems.push(`${f}：报告里没有这一份`); continue; }
    for (const row of rows) {
      const lacking = REVIEW_DIMENSIONS.filter(d => !String(row[d]?.evidence ?? '').trim());
      if (lacking.length) problems.push(`${f}：${lacking.join('、')} 没写证据`);
      for (const d of REVIEW_DIMENSIONS) {
        const v = String(row[d]?.verdict ?? '').trim().toUpperCase();
        if (!REVIEW_VERDICTS.includes(v)) problems.push(`${f}：${d} 的结论「${row[d]?.verdict ?? ''}」不在 ${REVIEW_VERDICTS.join(' / ')} 里`);
        else if (!['PASS', 'WARN'].includes(v)) problems.push(`${f}：${d} 判 ${v}——${v === 'FAIL' ? '改完这份知识再审' : '没有审完，不算适配完成'}`);
      }
    }
  }
  for (const key of ['blocking', 'unreviewed']) {
    if (!Array.isArray(r[key])) problems.push(`\`${key}\` 不是列表（没有就写空列表）`);
    else if (r[key].length) problems.push(`\`${key}\` 还有 ${r[key].length} 项：${r[key].map(x => (typeof x === 'string' ? x : JSON.stringify(x))).join('；')}`);
  }
  if (!String(r.executor ?? '').trim()) problems.push('`executor` 没写宿主返回的独立执行或会话引用');
  return problems.length ? { status: 'incomplete', reportDigest: r.digest, problems } : { status: 'valid', reportDigest: r.digest, executor: r.executor };
}

async function knowledgeReview(digest, files, persistedDigest = null) {
  const file = join(TDIR, ...REVIEW_REL.split('/'));
  const base = { path: REVIEW_REL, reviewed_knowledge_digest: persistedDigest ?? null };
  if (!existsSync(file)) {
    if (persistedDigest && persistedDigest === digest) return { ...base, status: 'valid', source: 'persisted', local_present: false };
    const msg = persistedDigest
      ? `${REVIEW_REL} 不在且持久 reviewed_knowledge_digest（${persistedDigest}）与当前摘要（${digest}）不一致：需独立重审`
      : `${REVIEW_REL} 不在：还没有独立审查报告`;
    return { ...base, status: 'missing', source: 'none', local_present: false, problems: [msg] };
  }
  const st = lstatSync(file);
  if (st.isSymbolicLink() || !st.isFile()) return { ...base, status: 'invalid', source: 'local', local_present: true, local_status: 'invalid', problems: [`${REVIEW_REL} 不是普通文件（拒绝符号链接或目录）`] };
  const res = await validateReviewContent(read(file), digest, files);
  if (res.status === 'stale' && persistedDigest && persistedDigest === digest) {
    return { ...base, status: 'valid', source: 'persisted', local_present: true, local_status: 'stale_old_object', local_digest: res.reportDigest, note: `本机 ${REVIEW_REL} 属于旧摘要（${res.reportDigest}），当前知识已由持久 reviewed_knowledge_digest 证明` };
  }
  return { ...base, ...res, source: 'local', local_present: true, local_status: res.status, sha256: sha256Buf(readFileSync(file)) };
}

async function knowledgeCheck() {
  try {
    const api = await import(pathToFileURL(join(BASE_DIR, 'hooks', 'shared', 'knowledge.mjs')).href);
    const parsedBiz = api.parseBizKnowledgeManifest(TARGET, TDIR, BIZ_MANIFEST);
    const k = api.activeKnowledge(TARGET);
    const problems = api.selfCheck(TARGET, k);
    if (problems.length) return { status: 'FAIL', problems };
    const entries = parsedBiz.entries;
    const files = entries.filter(e => e.enabled).map(e => e.file);
    const counts = {};
    for (const kind of ['facts', 'constraints', 'patterns']) {
      for (const x of k[kind]) counts[`${kind} × ${x.form}`] = (counts[`${kind} × ${x.form}`] ?? 0) + 1;
    }
    const byUse = new Map();
    for (const x of [...k.facts, ...k.constraints, ...k.patterns]) {
      const use = String(x.appliesWhen ?? '').trim();
      byUse.set(use, [...(byUse.get(use) ?? []), x.file]);
    }
    const sameUse = [...byUse].filter(([, list]) => list.length > 1)
      .map(([appliesWhen, list]) => ({ appliesWhen, files: list }));
    const digest = knowledgeDigest(entries);
    const persistedDigest = parsedBiz?.reviewed_knowledge_digest ?? null;
    return {
      status: 'PASS', counts, digest, files,
      review: await knowledgeReview(digest, files, persistedDigest),
      sameUse: { note: '同用途声明候选，须语义核对', groups: sameUse },
    };
  } catch (e) {
    return { status: 'FAIL', problems: [String(e?.message ?? e)] };
  }
}

function publishExclusive(dstFile, buf, expectedSha = sha256Buf(buf)) {
  mkdirSync(dirname(dstFile), { recursive: true });
  const tmpFile = join(dirname(dstFile), `.${basename(dstFile)}.${process.pid}.${Date.now()}.tmp`);
  let fd = null;
  try {
    fd = openSync(tmpFile, 'wx');
    writeSync(fd, buf);
    fsyncSync(fd);
    closeSync(fd);
    fd = null;
    if (sha256Buf(readFileSync(tmpFile)) !== expectedSha) return { ok: false, reason: 'temp_verify_failed' };
    try {
      linkSync(tmpFile, dstFile);
    } catch (e) {
      if (e?.code === 'EEXIST') return { ok: false, reason: 'target_exists' };
      return { ok: false, reason: 'publish_unsupported', message: e?.message ?? String(e) };
    }
  } finally {
    if (fd !== null) { try { closeSync(fd); } catch {} }
    try { if (existsSync(tmpFile)) rmSync(tmpFile, { force: true }); } catch {}
  }
  return sha256Buf(readFileSync(dstFile)) === expectedSha ? { ok: true } : { ok: false, reason: 'readback_mismatch' };
}

function classifyKnowledgeDoc(absPath, rootReal) {
  const st = lstatSync(absPath);
  if (st.isSymbolicLink() || !st.isFile()) return { state: 'skip', reason: '非普通文件' };
  const rp = realpathSync(absPath);
  if (rootReal && !rp.toLowerCase().startsWith(`${rootReal.toLowerCase()}${sep}`)) return { state: 'skip', reason: '越出目录' };
  const text = read(absPath);
  const m = text.match(/^---\r?\n([\s\S]*?)\r?\n---\r?\n/);
  if (!m) return { state: 'non_knowledge' };
  let fm;
  try { fm = parseYaml(m[1]); } catch (e) { return { state: 'bad', reason: `frontmatter YAML 损坏（${e.message}）` }; }
  if (!fm || typeof fm !== 'object' || Array.isArray(fm)) return { state: 'non_knowledge' };
  const kind = String(fm.kind ?? '').trim();
  if (!Object.hasOwn(KNOWLEDGE_FORMS, kind)) return { state: 'non_knowledge' };
  const form = String(fm.form ?? '').trim(), when = String(fm.applies_when ?? '').trim();
  if (!KNOWLEDGE_FORMS[kind].includes(form)) return { state: 'bad', reason: `kind=${kind} 与 form=${form || '缺失'} 不合法` };
  if (!when) return { state: 'bad', reason: '缺少 applies_when' };
  return { state: 'valid' };
}

function scanKnowledgeDocs(dir) {
  const valid = [], bad = [];
  if (!existsSync(dir) || lstatSync(dir).isSymbolicLink() || !lstatSync(dir).isDirectory()) return { valid, bad };
  const rootReal = realpathSync(dir);
  for (const p of walk(dir)) {
    if (!p.endsWith('.md') || p === 'manifest.yaml') continue;
    const c = classifyKnowledgeDoc(join(dir, ...p.split('/')), rootReal);
    if (c.state === 'valid') valid.push(p);
    else if (c.state === 'bad') bad.push(`${p}（${c.reason}）`);
  }
  return { valid, bad };
}

function pruneEmptyDirs(startDir, stopDir) {
  const stopReal = existsSync(stopDir) ? realpathSync(stopDir) : resolve(stopDir);
  let cur = startDir;
  while (existsSync(cur)) {
    const st = lstatSync(cur);
    if (st.isSymbolicLink() || !st.isDirectory()) break;
    const curReal = realpathSync(cur);
    if (curReal.length < stopReal.length || !curReal.toLowerCase().startsWith(stopReal.toLowerCase())) break;
    try {
      if (readdirSync(cur).length) break;
      rmdirSync(cur);
    } catch { break; }
    if (curReal.toLowerCase() === stopReal.toLowerCase()) break;
    cur = dirname(cur);
  }
}

function syncBizKnowledgeManifest(dryRun = false, preParsedEntries = null) {
  const bizRoot = join(TDIR, 'devops', 'knowledge');
  const bizManifest = join(bizRoot, 'manifest.yaml');
  const legacyRoot = join(TDIR, KNOWLEDGE);
  const legacy = scanKnowledgeDocs(legacyRoot);
  const conflicts = [...legacy.bad.map(b => `旧知识格式损坏：knowledge/${b}`)];
  const written = [], reused = [], cleaned = [];
  const conflictPaths = new Set();
  const bizRootReal = () => (existsSync(bizRoot) ? realpathSync(bizRoot) : null);

  const inspectOrPublish = (list, allowWrite) => {
    for (const p of list) {
      const src = join(legacyRoot, ...p.split('/'));
      const dst = join(bizRoot, ...p.split('/'));
      let srcBuf;
      try { srcBuf = readFileSync(src); } catch (e) {
        conflicts.push(`knowledge/${p} 读取失败（${e.message}）：保留原件`);
        conflictPaths.add(p);
        continue;
      }
      const checkExistingTarget = () => {
        const c = classifyKnowledgeDoc(dst, bizRootReal());
        if (c.state !== 'valid') {
          conflicts.push(`devops/knowledge/${p} 已有目标件无效或非普通文件（${c.reason ?? c.state}）：保留原件`);
          conflictPaths.add(p);
          return false;
        }
        let dstBuf;
        try { dstBuf = readFileSync(dst); } catch (e) {
          conflicts.push(`devops/knowledge/${p} 目标读回失败（${e.message}）：保留原件`);
          conflictPaths.add(p);
          return false;
        }
        if (!dstBuf.equals(srcBuf)) {
          conflicts.push(`devops/knowledge/${p} 与外层旧知识 knowledge/${p} 内容不同：保留目标为生效稿、旧件为分歧原件，人工合入后再移除旧件`);
          conflictPaths.add(p);
          return false;
        }
        if (!reused.includes(`devops/knowledge/${p}`)) reused.push(`devops/knowledge/${p}`);
        return true;
      };
      if (existsSync(dst)) { checkExistingTarget(); continue; }
      if (!allowWrite) continue;
      const pub = publishExclusive(dst, srcBuf);
      if (pub.ok) written.push(`devops/knowledge/${p}`);
      else if (pub.reason === 'target_exists') checkExistingTarget();
      else {
        conflicts.push(`devops/knowledge/${p} 原子发布失败（${pub.reason}）：保留原件`);
        conflictPaths.add(p);
      }
    }
  };

  const cleanupMigratedLegacy = (registeredSet) => {
    if (dryRun) return;
    for (const p of legacy.valid) {
      if (conflictPaths.has(p) || !registeredSet.has(p.toLowerCase())) continue;
      const src = join(legacyRoot, ...p.split('/'));
      const dst = join(bizRoot, ...p.split('/'));
      if (!existsSync(src) || !existsSync(dst)) continue;
      try {
        const dstSt = lstatSync(dst), srcSt = lstatSync(src);
        if (dstSt.isSymbolicLink() || !dstSt.isFile() || srcSt.isSymbolicLink() || !srcSt.isFile()) continue;
        if (!readFileSync(dst).equals(readFileSync(src))) continue;
        rmSync(src, { force: false });
        cleaned.push(`knowledge/${p}`);
        pruneEmptyDirs(dirname(src), legacyRoot);
      } catch (e) {
        conflicts.push(`knowledge/${p} 清理旧源失败（${e.message}）：保留原件`);
        conflictPaths.add(p);
      }
    }
  };

  const handleExisting = () => {
    let entries = preParsedEntries;
    let manifestSha = null;
    try {
      manifestSha = sha256Buf(readFileSync(bizManifest));
      if (!entries) entries = parseBizKnowledgeManifest(TARGET, TDIR, bizManifest).entries;
    } catch (e) {
      return { created: false, written: [], reused: [], pending: [], conflicts: [e.message], cleaned: [] };
    }
    inspectOrPublish(legacy.valid, !dryRun);
    let freshEntries = entries;
    if (!dryRun) {
      try {
        if (sha256Buf(readFileSync(bizManifest)) !== manifestSha) {
          freshEntries = parseBizKnowledgeManifest(TARGET, TDIR, bizManifest).entries;
        }
      } catch (e) {
        return { created: false, written, reused, pending: [], conflicts: [...conflicts, e.message], cleaned: [] };
      }
    }
    const freshKnown = new Set(freshEntries.map(e => e.path.toLowerCase()));
    cleanupMigratedLegacy(freshKnown);
    const pending = legacy.valid.filter(p => !freshKnown.has(p.toLowerCase()) && !conflictPaths.has(p)).sort();
    return { created: false, written, reused, pending, conflicts, cleaned };
  };

  // 已有清单直接走登记分支，不扫描整个 devops/knowledge 目录；仅首次缺清单建档时分类目录
  if (existsSync(bizManifest)) return handleExisting();
  // 优先读取旧知识清单（<ext>/knowledge/manifest.yaml）中的明确启停与顺序；无可靠启用依据的候选不得无条件写 true 或提前清理旧源
  const legacyManifest = join(legacyRoot, 'manifest.yaml');
  let priorEntries = [];
  if (existsSync(legacyManifest)) {
    try {
      const lmDoc = parseYaml(read(legacyManifest), { filePath: legacyManifest, projectRoot: TARGET });
      if (lmDoc && typeof lmDoc === 'object' && Array.isArray(lmDoc.entries)) {
        for (const item of lmDoc.entries) {
          if (item && typeof item.path === 'string' && item.path.trim() && typeof item.enabled === 'boolean') {
            priorEntries.push({ path: item.path.trim().replace(/\\/g, '/'), enabled: item.enabled });
          }
        }
      }
    } catch (e) {
      conflicts.push(`旧知识清单 knowledge/manifest.yaml 读取失败（${e.message}）：保留原件`);
    }
  }
  const priorKnown = new Set(priorEntries.map(e => e.path.toLowerCase()));
  inspectOrPublish(legacy.valid, !dryRun);
  if (conflicts.length) return { created: false, written, reused, pending: [], conflicts, cleaned: [] };
  const existing = scanKnowledgeDocs(bizRoot);
  const allValid = [...new Set([...existing.valid, ...legacy.valid])].sort();
  const validSet = new Set(allValid.map(p => p.toLowerCase()));
  const confirmedEntries = priorEntries.filter(e => validSet.has(e.path.toLowerCase()));
  const confirmedSet = new Set(confirmedEntries.map(e => e.path.toLowerCase()));
  const unconfirmed = allValid.filter(p => !confirmedSet.has(p.toLowerCase())).sort();
  if (dryRun) return { created: false, written: [], reused, pending: unconfirmed, conflicts: [], cleaned: [] };
  const text = confirmedEntries.length
    ? `entries:\n${confirmedEntries.map(e => `  - {path: ${yamlStr(e.path)}, enabled: ${e.enabled ? 'true' : 'false'}}`).join('\n')}\n`
    : 'entries: []\n';
  const pub = publishExclusive(bizManifest, Buffer.from(text, 'utf8'));
  if (pub.reason === 'target_exists') return handleExisting();
  if (!pub.ok) { conflicts.push(`devops/knowledge/manifest.yaml 原子发布失败（${pub.reason}）：保留原件`); return { created: false, written, reused, pending: [], conflicts, cleaned: [] }; }
  let createdEntries = [];
  try { createdEntries = parseBizKnowledgeManifest(TARGET, TDIR, bizManifest).entries; } catch (e) {
    return { created: false, written: [...written, 'devops/knowledge/manifest.yaml'], reused, pending: unconfirmed, conflicts: [e.message], cleaned: [] };
  }
  // 仅清理已有可靠旧登记且同字节迁入的旧源；未确认候选的旧源原样保留待确认
  cleanupMigratedLegacy(new Set(createdEntries.map(e => e.path.toLowerCase()).filter(p => priorKnown.has(p))));
  return { created: true, written: [...written, 'devops/knowledge/manifest.yaml'], reused, pending: unconfirmed, conflicts: [], cleaned };
}

function pendingKnowledgeState(preParsedEntries = null) {
  const { pending, conflicts } = syncBizKnowledgeManifest(true, preParsedEntries);
  return { pending, conflicts };
}

async function followUp(adaptation = targetAdaptation(), preMigration = null) {
  const since = adaptation.doc.adapted_for ?? null;
  const adapters = adaptersStatus();
  const check = await knowledgeCheck();
  const kMig = preMigration ?? pendingKnowledgeState(adaptation.entries ?? null);
  const items = { 知识: [], 对接层: [] };
  if (check.status !== 'PASS') {
    for (const p of check.problems ?? []) items.知识.push(p);
  }
  for (const c of kMig.conflicts ?? []) items.知识.push(`待迁冲突：${c}`);
  for (const p of kMig.pending ?? []) items.知识.push(`待登记旧知识：${p}`);
  const adGap = adapterGap(adapters);
  if (adGap) items.对接层.push(adGap);
  return { since: since ?? '0', installed: PKG_VERSION, items, adapters, check };
}

function evaluateCompletion(f, kMig, entryEval = null, adaptation = targetAdaptation()) {
  const pendingReasons = [], nextActions = [];
  if (entryEval?.problems?.length) {
    pendingReasons.push(`plugin_entries:${entryEval.problems.length}`);
    nextActions.push(`修复宿主入口/桥接问题：${entryEval.problems.join('；')}`);
  }
  if (f.check.status !== 'PASS') {
    pendingReasons.push(`knowledge_check:${f.check.status}`);
    nextActions.push('补齐或修正 devops/knowledge/ 私有知识清单与知识正文并重跑 --check');
  }
  if (kMig.conflicts.length) {
    pendingReasons.push(`knowledge_migration_conflicts:${kMig.conflicts.length}`);
    nextActions.push('先解决外层旧知识与 devops/knowledge 的冲突项');
  }
  if (kMig.pending.length) {
    pendingReasons.push(`pending_knowledge_registration:${kMig.pending.length}`);
    nextActions.push('登记或显式停用待迁旧知识，再重新独立审查');
  }
  const revStatus = f.check.review?.status ?? 'missing';
  const localReviewValid = f.check.review?.source === 'local' && revStatus === 'valid';
  if (revStatus !== 'valid') {
    pendingReasons.push(`knowledge_review:${revStatus}`);
    nextActions.push('按 story-adaptation/reference/knowledge-review.md 完成独立知识审查并落盘 devops/.adapt/knowledge-review.md');
  }
  const adGap = adapterGap(f.adapters);
  if (adGap) {
    pendingReasons.push(`adapters:${f.adapters.status}`);
    nextActions.push('补齐 devops/adapters/scripts/{story.js,token.js} 环境对接脚本');
  }
  const adaptedFor = adaptation.doc.adapted_for ?? null;
  const reviewedDigest = adaptation.doc.reviewed_knowledge_digest ?? null;
  const knowledgeReady = f.check.status === 'PASS' && !kMig.conflicts.length && !kMig.pending.length && revStatus === 'valid';
  const canReuseLocalReview = knowledgeReady && localReviewValid;
  let reuseLocalReview = false;
  if (adaptedFor !== PKG_VERSION) {
    reuseLocalReview = canReuseLocalReview && adaptedFor != null;
    pendingReasons.push(`adapted_for:${adaptedFor}!=${PKG_VERSION}`);
    const otherBlocked = Boolean(entryEval?.problems?.length || adGap);
    nextActions.push(reuseLocalReview
      ? (otherBlocked
        ? `复用本机同摘要有效独审报告（${REVIEW_REL}，摘要 ${f.check.digest}），无需重审；先解决入口/对接待办，再执行 adapt-scan.mjs --check 与 --mark-adapted 更新游标至 ${PKG_VERSION}`
        : `复用本机同摘要有效独审报告（${REVIEW_REL}，摘要 ${f.check.digest}），无需重审；直接执行 adapt-scan.mjs --check 与 --mark-adapted 更新游标至 ${PKG_VERSION}`)
      : '完成知识审查与对接核验后执行 adapt-scan.mjs --mark-adapted 写入当前版本游标与持久摘要');
  } else if (f.check.digest && reviewedDigest !== f.check.digest) {
    reuseLocalReview = canReuseLocalReview;
    pendingReasons.push(`reviewed_knowledge_digest:${reviewedDigest}!=${f.check.digest}`);
    const otherBlocked = Boolean(entryEval?.problems?.length || adGap);
    nextActions.push(reuseLocalReview
      ? (otherBlocked
        ? `复用本机同摘要有效独审报告（${REVIEW_REL}，摘要 ${f.check.digest}），无需重审；先解决入口/对接待办，再执行 adapt-scan.mjs --check 与 --mark-adapted 更新 reviewed_knowledge_digest`
        : `复用本机同摘要有效独审报告（${REVIEW_REL}，摘要 ${f.check.digest}），无需重审；直接执行 adapt-scan.mjs --check 与 --mark-adapted 更新 reviewed_knowledge_digest`)
      : '完成当前知识独立审查后执行 adapt-scan.mjs --mark-adapted 更新 reviewed_knowledge_digest');
  }
  return { complete: pendingReasons.length === 0, pendingReasons, nextActions, reuseLocalReview, localReviewValid, knowledgeReady };
}

function ordinaryFileBuf(f, label, missingMsg = null, code = 1) {
  if (!existsSync(f)) die(missingMsg ?? `写前复核发现 ${label} 已消失：已停止写入，请重读后重试`, code);
  const st = lstatSync(f);
  if (st.isSymbolicLink() || !st.isFile()) die(`${label} 不是普通文件（拒绝链接或目录）`, code);
  return readFileSync(f);
}

function patchBizManifestFields(rawText, updates) {
  const eol = rawText.includes('\r\n') ? '\r\n' : '\n', srcLines = rawText.replace(/\r?\n$/, '').split(/\r?\n/);
  const keys = Object.keys(updates), found = new Set(), out = [];
  for (let i = 0; i < srcLines.length; i += 1) {
    const line = srcLines[i], hit = keys.find(k => new RegExp(`^${k}\\s*:`).test(line));
    if (!hit) { out.push(line); continue; }
    found.add(hit);
    out.push(`${hit}: ${JSON.stringify(updates[hit])}`);
    if (new RegExp(`^${hit}\\s*:\\s*([|>-][^#]*)?(?:#.*)?$`).test(line)) while (i + 1 < srcLines.length && /^[ \t]+\S/.test(srcLines[i + 1])) i += 1;
  }
  for (const k of keys) if (!found.has(k)) out.push(`${k}: ${JSON.stringify(updates[k])}`);
  return `${out.join(eol)}${eol}`;
}

function evaluatePluginEntries(adaptation) {
  try {
    return evaluateDevopsEntries(TARGET, adaptation, { purpose: PURPOSE });
  } catch (e) {
    return {
      status: 'corrupt_manifest',
      purpose: PURPOSE,
      enabled: false,
      disabled: false,
      state: 'error',
      pending_upgrade: null,
      present_bridges: [],
      active_bindings: [],
      selected_bindings: [],
      unselected_bindings: [],
      broken_bindings: [],
      missing_for_purpose: [],
      unsupported: [],
      problems: [`宿主入口核不了（${e.message}）`],
      warnings: [],
    };
  }
}

function summarizeCapabilities(entryEval) {
  const byId = new Map((entryEval?.selected_bindings ?? []).map(b => [b.id, b]));
  const stateOf = (id) => {
    const b = byId.get(id);
    if (!b) return 'not_declared';
    if (b.scheduled) return 'scheduled';
    if (b.selected) return 'broken';
    const unsel = (entryEval?.unselected_bindings ?? []).find(u => u.id === id);
    return unsel?.reason ?? 'unselected_origin_unknown';
  };
  const defs = [
    ['story_policy', 'story-policy', '企业 AR 必交与免写规则（未启用不执行企业规则裁定）'],
    ['story_write', 'story-write-knowledge', '正式 Story 写作指引与写域'],
    ['story_review', 'story-review', '同包独立审读方法（与企业规则配套生效）'],
    ['story_validation', 'story-validation', 'Story 末稿确定性专业校验（默认关闭，获准启用后生效）'],
    ['story_local_tool', 'story-local-tool', '本地图形渲染与同字节复制工具'],
    ['story_archive', 'story-archive-action', '受管需求系统归档动作（仅本地稿可保持关闭）'],
    ['usage_entry', 'usage-entry', '主会话交付后结算使用记录入口'],
  ];
  const summary = {};
  const missing = [];
  for (const [key, id, impact] of defs) {
    const st = stateOf(id);
    summary[key] = st;
    if (st !== 'scheduled') {
      missing.push({
        id,
        state: st,
        impact,
        enable_command: `npx ts-node scripts/extension.ts enable --ability devops --binding ${id} --project-root ${shellArg(TARGET)}`,
      });
    }
  }
  return { ...summary, missing };
}

function adaptIgnoreStatus(root = TARGET) {
  const ed = extDir(root).replace(/\\/g, '/').replace(/^\/+|\/+$/g, '');
  const reviewPath = `${ed}/${REVIEW_REL}`;
  const adaptRel = `${ed}/devops/.adapt`;
  if (!repoInfo(root).ok) return { inRepo: false, ignored: true, tracked: false, reviewPath, adaptRel };
  const trackedOut = git(root, ['ls-files', '--', adaptRel]).out.trim();
  const tracked = Boolean(trackedOut);
  const ignored = git(root, ['check-ignore', '-q', '--no-index', reviewPath]).ok;
  return { inRepo: true, ignored, tracked, trackedFiles: tracked ? trackedOut.split(/\r?\n/).filter(Boolean) : [], reviewPath, adaptRel };
}

function ensureAdaptDir() {
  const adaptDir = join(TDIR, 'devops', '.adapt'), gi = join(adaptDir, '.gitignore');
  if (existsSync(adaptDir)) {
    const st = lstatSync(adaptDir);
    if (st.isSymbolicLink() || !st.isDirectory()) die(`${extDir(TARGET)}/devops/.adapt 不是普通目录（拒绝链接或文件）`, 1);
  } else mkdirSync(adaptDir, { recursive: true });
  if (existsSync(gi)) {
    const st = lstatSync(gi);
    if (st.isSymbolicLink() || !st.isFile()) die(`${extDir(TARGET)}/devops/.adapt/.gitignore 不是普通文件（拒绝链接或目录）`, 1);
  }
  const ig0 = adaptIgnoreStatus(TARGET);
  if (ig0.tracked) die(`${ig0.adaptRel} 下存在已被 Git 跟踪的文件（${ig0.trackedFiles.join('、')}）：请先从索引移除后再继续`, 1);
  if (ig0.ignored) return false;
  if (existsSync(gi)) {
    die(`已有 ${ig0.adaptRel}/.gitignore，但 ${ig0.reviewPath} 仍未被 Git 忽略：请核对生效忽略规则冲突并由规则负责方修正`, 1);
  }
  const fd = openSync(gi, 'wx');
  try { writeSync(fd, '*\n', 'utf8'); } finally { closeSync(fd); }
  const ig1 = adaptIgnoreStatus(TARGET);
  if (!ig1.ignored) {
    die(`已写入 ${ig1.adaptRel}/.gitignore，但 ${ig1.reviewPath} 仍未被 Git 忽略（可能被上层否定规则覆盖）：请由规则负责方核查`, 1);
  }
  return true;
}

async function inspectAdaptState({ entryEval = null } = {}) {
  const adaptation = targetAdaptation();
  const f = await followUp(adaptation);
  const kMig = pendingKnowledgeState(adaptation.entries);
  const entriesEval = entryEval ?? evaluatePluginEntries(adaptation);
  const evalRes = evaluateCompletion(f, kMig, entriesEval, adaptation);
  return { adaptation, f, kMig, entryEval: entriesEval, evalRes };
}

function failOnManifestLock(lockFile = MANIFEST_LOCK) {
  let info = '';
  try {
    const raw = read(lockFile).trim(), meta = raw.startsWith('{') ? JSON.parse(raw) : { pid: Number(raw) };
    const pid = Number(meta?.pid);
    info = `（pid=${pid || '未知'}${meta?.startedAt ? `，开始=${meta.startedAt}` : ''}）`;
  } catch {}
  die(`检测到适配写锁 ${rel(TDIR, lockFile)}${info}：已停止写入。确认无其他适配进程运行后，删除该锁文件再重跑`, 1);
}

function writeBizManifestCursor(expectedDigest, preManifestBuf, preReviewBuf) {
  const reviewFile = join(TDIR, ...REVIEW_REL.split('/'));
  const preSha = sha256Buf(preManifestBuf), preRevSha = sha256Buf(preReviewBuf);
  const mDir = dirname(BIZ_MANIFEST), mBase = basename(BIZ_MANIFEST);
  ensureAdaptDir();
  const lockFile = MANIFEST_LOCK;
  const tag = `${process.pid}.${Date.now()}`;
  let lockFd = null, tmpPath = null;
  const cleanup = () => {
    if (tmpPath) { try { if (existsSync(tmpPath)) rmSync(tmpPath, { force: true }); } catch {} tmpPath = null; }
    if (lockFd !== null) { try { closeSync(lockFd); } catch {} lockFd = null; }
    try { if (existsSync(lockFile)) rmSync(lockFile, { force: true }); } catch {}
  };
  try {
    lockFd = openSync(lockFile, 'wx');
    writeSync(lockFd, `${JSON.stringify({ pid: process.pid, startedAt: new Date().toISOString(), target: BIZ_KNOWLEDGE_MANIFEST })}\n`, 'utf8');
  } catch (e) {
    if (lockFd !== null) {
      try { closeSync(lockFd); } catch {}
      lockFd = null;
      try { if (existsSync(lockFile)) rmSync(lockFile, { force: true }); } catch {}
    }
    if (e?.code === 'EEXIST') failOnManifestLock(lockFile);
    throw e;
  }
  const verifyUnchanged = (phase) => {
    const curBuf = ordinaryFileBuf(BIZ_MANIFEST, BIZ_KNOWLEDGE_MANIFEST);
    const curRev = ordinaryFileBuf(reviewFile, REVIEW_REL);
    if (sha256Buf(curBuf) !== preSha) die(`${phase}复核发现 ${BIZ_KNOWLEDGE_MANIFEST} 已被修改：已停止写入并保留原件，请重新读取后重试`, 1);
    if (sha256Buf(curRev) !== preRevSha) die(`${phase}复核发现本机独审报告 ${REVIEW_REL} 已变更：已停止写入，请重跑 --status / --mark-adapted`, 1);
    const parsed = parseBizKnowledgeManifest(TARGET, TDIR, BIZ_MANIFEST);
    if (knowledgeDigest(parsed.entries) !== expectedDigest) die(`${phase}复核发现知识正文或登记摘要已变化：已停止写入，请重新核对并独审`, 1);
    return { curBuf, parsed };
  };
  process.once('exit', cleanup);
  try {
    const { curBuf, parsed: fresh } = verifyUnchanged('写前');
    const fp = pendingKnowledgeState(fresh.entries);
    if (fp.conflicts.length || fp.pending.length) die('写前复核发现新的待登记旧知识或清单冲突：已停止写入', 1);
    if (fresh.adapted_for === PKG_VERSION && fresh.reviewed_knowledge_digest === expectedDigest) return { changed: false };
    const nextBuf = Buffer.from(patchBizManifestFields(curBuf.toString('utf8'), { adapted_for: PKG_VERSION, reviewed_knowledge_digest: expectedDigest }), 'utf8');
    const nextSha = sha256Buf(nextBuf);
    tmpPath = join(mDir, `.${mBase}.tmp.${tag}`);
    let tfd = null;
    try {
      tfd = openSync(tmpPath, 'wx');
      writeSync(tfd, nextBuf, 0, nextBuf.length, 0);
      fsyncSync(tfd);
    } finally { if (tfd !== null) closeSync(tfd); }
    verifyUnchanged('替换前');
    try {
      renameSync(tmpPath, BIZ_MANIFEST);
    } catch (e) {
      die(`原子替换 ${BIZ_KNOWLEDGE_MANIFEST} 失败（${e?.message ?? e}）：已保留原件并清理临时文件，请排障后重试`, 1);
    }
    tmpPath = null;
    if (sha256Buf(ordinaryFileBuf(BIZ_MANIFEST, BIZ_KNOWLEDGE_MANIFEST)) !== nextSha) {
      die(`提交后复核发现 ${BIZ_KNOWLEDGE_MANIFEST} 内容与刚写入的游标不一致：请重新核对后重跑 --status / --mark-adapted`, 1);
    }
    const rb = parseBizKnowledgeManifest(TARGET, TDIR, BIZ_MANIFEST);
    if (rb.adapted_for !== PKG_VERSION || rb.reviewed_knowledge_digest !== expectedDigest || knowledgeDigest(rb.entries) !== expectedDigest) {
      die(`写回读回校验失败：${BIZ_KNOWLEDGE_MANIFEST} 内容与预期不一致`, 1);
    }
    return { changed: true };
  } finally {
    process.off('exit', cleanup);
    cleanup();
  }
}

function reviewGap(f) {
  if (f.check.status !== 'PASS' || f.check.review?.status === 'valid') return null;
  const r = f.check.review ?? { status: 'missing', problems: ['缺少独立审查结果'] };
  return `知识独审未通过（${r.status}）：${(r.problems ?? []).join('；')}——先用 --status 获取当前摘要 ${f.check.digest ?? ''}，按 reference/knowledge-review.md 交独立审查`;
}

async function printFollowUp() {
  const { adaptation, f, kMig, entryEval, evalRes } = await inspectAdaptState();
  const adGap = adapterGap(f.adapters), rGap = reviewGap(f), kItems = f.items.知识 ?? [], kFiles = f.check.files ?? [];
  const hasDiffs = Object.values(f.items).some(l => l.length);
  const kState = adaptation.error ? '清单损坏' : (evalRes.knowledgeReady || evalRes.reuseLocalReview) ? '知识可用' : (kFiles.length && f.check.status !== 'PASS' ? '知识加载失败' : '知识待写');
  console.log(`[adapt-scan] 状态：机制已安装（${PKG_VERSION}） / 入口 ${entryEval.status} / ${kState}（登记 ${kFiles.length} 份，可读 ${kFiles.length} 份，校验 ${f.check.status}） / 对接 ${f.adapters.status}`);
  if (!evalRes.complete) {
    if (entryEval.problems.length) console.log(`[adapt-scan] 宿主入口问题：${entryEval.problems.join('；')}`);
    if (entryEval.warnings.length) console.log(`[adapt-scan] 宿主入口限制提示：${entryEval.warnings.join('；')}`);
    if (f.check.status !== 'PASS') console.log(`[adapt-scan] 知识加载失败：${f.check.problems.join('；')}`);
    if (kMig.conflicts.length) console.log(`[adapt-scan] 待迁旧知识或清单异常：${kMig.conflicts.join('；')}`);
    if (kMig.pending.length) console.log(`[adapt-scan] 仍有 ${kMig.pending.length} 项合法旧知识未登记（${kMig.pending.join('、')}）：先在 devops/knowledge/manifest.yaml 登记或显式停用，再完成适配`);
    if (rGap) console.log(`[adapt-scan] ${rGap}`);
    if (adGap) console.log(`[adapt-scan] 尚欠对接层：${adGap}`);
    const cursorMatches = (adaptation.doc.adapted_for ?? null) === PKG_VERSION
      && (!f.check.digest || (adaptation.doc.reviewed_knowledge_digest ?? null) === f.check.digest);
    if (adaptation.error) {
      console.log('[adapt-scan] 保留原件并修复业务知识清单，复查 --status 后再接续适配');
    } else if (evalRes.reuseLocalReview) {
      const prefix = entryEval.problems.length || adGap
        ? `入口或对接尚有待办（${evalRes.nextActions.filter(a => !a.startsWith('复用本机')).join('；')}），`
        : '';
      console.log(`[adapt-scan] 下一步：${prefix}游标或持久摘要待同步（当前 ${f.since} → ${PKG_VERSION}），当前知识与结构均符合现行协议，且本机 ${REVIEW_REL} 与当前知识摘要（${f.check.digest}）一致且有效——直接复用该本机独审报告，无需重审；确认后执行 --check 与 --mark-adapted 更新 adapted_for 与 reviewed_knowledge_digest`);
    } else if (evalRes.knowledgeReady && !hasDiffs && cursorMatches) {
      console.log(`[adapt-scan] 下一步：知识、独审结论与版本游标（${PKG_VERSION}）已就绪，无需重写或重审知识；仅待解决：${evalRes.nextActions.join('；')}`);
    } else {
      const branch = f.since === '0'
        ? (!kFiles.length
          ? '首次安装且正式知识为空：先从仓内一个常规业务操作起手，走 knowledge-adaptation.md「首次安装作者」与 knowledge-topics.md 取证起草'
          : f.check.status === 'PASS'
            ? '无游标但已有正式知识可读：走 knowledge-adaptation.md「无游标已有知识」，核对当前工程真源并保留有效原文与编号，不自行推测游标'
            : '无游标且已有知识登记但加载失败：先按上面错误修好已有知识或登记并保住现稿，不派首次重写')
        : (!kItems.length
          ? (evalRes.localReviewValid
            ? `已适配 ${f.since}，当前无结构差异且本机 ${REVIEW_REL} 与当前摘要一致且有效（可复用，无需重审）：完成其余待办后执行 --check 与 --mark-adapted`
            : `已有知识缺少可复用的同摘要本机有效独审报告：保留游标 ${f.since}，先用 --status 获取当前摘要并按 reference/knowledge-review.md 交独立审查后执行 --mark-adapted`)
          : `已适配 ${f.since}，按当前实测差异走 knowledge-adaptation.md「已有知识的升级作者」定向修订`);
      console.log(`[adapt-scan] 下一步：${branch}；确认获准后改动目标仓；选中的知识（含独审）与对接适配交回后跑 --mark-adapted 记 adapted_for 与 reviewed_knowledge_digest`);
    }
  } else {
    console.log(`[adapt-scan] 目标已按包的版本适配，入口、知识与对接（${f.adapters.status}）已核，adapted_for 已为 ${PKG_VERSION}`);
    if (entryEval.warnings.length) console.log(`[adapt-scan] 宿主入口限制提示（不影响已完成宿主的适配）：${entryEval.warnings.join('；')}`);
  }
  console.log(`[adapt-scan] 当前差异与状态：${JSON.stringify({ ...f, entries: entryEval, adaptation_complete: evalRes.complete, pending_reasons: evalRes.pendingReasons })}`);
  return f.check.status === 'PASS' && !entryEval.problems.length;
}

if (mode === '--status') {
  const { adaptation, f, kMig, entryEval, evalRes } = await inspectAdaptState();
  const out = {
    mode: 'status',
    purpose: PURPOSE,
    package: { version: PKG_VERSION },
    target: {
      installed: entryEval.state !== 'missing', state: entryEval.status, version: PKG_VERSION,
      name: manifestValue(PKG_MANIFEST_TEXT, 'name'),
      description: manifestValue(PKG_MANIFEST_TEXT, 'description'),
      adapters: f.adapters,
      adapted_for: adaptation.doc.adapted_for ?? null,
      reviewed_knowledge_digest: adaptation.doc.reviewed_knowledge_digest ?? null,
    },
    entries: entryEval,
    capabilities: summarizeCapabilities(entryEval),
    items: f.items,
    knowledge: f.check,
    adaptation_complete: evalRes.complete,
    pending_reasons: evalRes.pendingReasons,
    next_actions: evalRes.nextActions,
  };
  if (kMig.pending.length) {
    out.pending_knowledge_registration = kMig.pending;
    out.pending_reason = '存在未登记的合法旧知识，需在 devops/knowledge/manifest.yaml 登记（启用后重审）或显式停用后再完成适配';
  }
  if (kMig.conflicts.length) out.knowledge_migration_conflicts = kMig.conflicts;
  console.log(JSON.stringify(out, null, 2));
  process.exit(f.check.status === 'PASS' && !entryEval.problems.length ? 0 : 1);
}

if (mode === '--mark-adapted') {
  if (existsSync(MANIFEST_LOCK)) failOnManifestLock();
  const entryEval = evaluatePluginEntries();
  if (entryEval.problems.length) die(`宿主入口核对不符，adapted_for 不写：\n  ${entryEval.problems.join('\n  ')}`, 2);
  const preManifestBuf = ordinaryFileBuf(BIZ_MANIFEST, BIZ_KNOWLEDGE_MANIFEST, `目标没有 ${BIZ_KNOWLEDGE_MANIFEST}：先 --apply 建立业务知识清单`, 2);
  const preReviewBuf = ordinaryFileBuf(join(TDIR, ...REVIEW_REL.split('/')), REVIEW_REL, `${REVIEW_REL} 不存在：--mark-adapted 每次必须核验当次本机独立审查报告，持久摘要不能替代本机报告`, 2);
  const { f, kMig } = await inspectAdaptState({ entryEval });
  if (f.check.status !== 'PASS') die(`知识不能按当前协议加载，适配还没做完：\n  ${f.check.problems.join('\n  ')}`, 2);
  if (kMig.conflicts.length) die(`业务知识清单或待迁旧知识存在异常，adapted_for 不写：\n  ${kMig.conflicts.join('\n  ')}`, 2);
  if (kMig.pending.length) {
    die(`仍有 ${kMig.pending.length} 项合法旧知识未在 ${extDir(TARGET)}/devops/knowledge/manifest.yaml 登记（${kMig.pending.join('、')}）：先完成登记（启用后重审）或显式停用，再跑 --mark-adapted，adapted_for 不写`, 2);
  }
  if (f.check.review?.source !== 'local' || f.check.review?.status !== 'valid') {
    const why = f.check.review?.local_status === 'stale_old_object'
      ? `本机 ${REVIEW_REL} 属于旧摘要（${f.check.review.local_digest}），不匹配当前摘要 ${f.check.digest}`
      : (reviewGap(f) ?? `本机 ${REVIEW_REL} 未通过当前摘要校验`);
    die(`${why}\n  --mark-adapted 必须核验当次本机普通审查报告，持久摘要不能替代，adapted_for 不写`, 2);
  }
  const adGap = adapterGap(f.adapters);
  if (adGap) die(`${adGap}；适配未完成，adapted_for 不写`, 2);
  const w = writeBizManifestCursor(f.check.digest, preManifestBuf, preReviewBuf);
  if (entryEval.warnings.length) console.log(`[adapt-scan] 宿主入口限制提示：${entryEval.warnings.join('；')}`);
  console.log(`[adapt-scan] 目标知识读回与本机独审通过，对接状态 ${f.adapters.status}（${f.adapters.dir}），${w.changed ? '已写入' : '已一致零写入'} ${BIZ_KNOWLEDGE_MANIFEST}（adapted_for=${PKG_VERSION}，reviewed_knowledge_digest=${f.check.digest}）`);
  process.exit(0);
}

if (mode === '--apply') {
  const dryRun = argv.includes('--dry-run');
  if (!repoInfo(TARGET).ok) {
    die(`目标不在 git 仓库内：${TARGET}\n  这一次要同步业务知识清单与运行期忽略规则，没存档的改动被盖掉就找不回来了。`);
  }
  if (existsSync(MANIFEST_LOCK)) failOnManifestLock();
  const kSync = syncBizKnowledgeManifest(dryRun);
  if (kSync.conflicts.length) {
    if (kSync.cleaned.length) console.error(`[adapt-scan] 已验证并清理已迁入旧源 ${kSync.cleaned.length} 项（${kSync.cleaned.join('、')}）`);
    if (kSync.pending.length) console.error(`[adapt-scan] 另有 ${kSync.pending.length} 项未登记待迁旧知识：${kSync.pending.join('、')}`);
    die(`停：业务知识清单或待迁文件存在异常：\n  ${kSync.conflicts.join('\n  ')}\n  冲突项原件均已保留，游标未改`, 2);
  }
  if (kSync.pending.length) {
    const mRel = `${extDir(TARGET)}/devops/knowledge/manifest.yaml`;
    console.error(`[adapt-scan] 现有业务知识清单 ${mRel} 保持原字节未覆盖，待知识维护者登记 ${kSync.pending.length} 项：`);
    if (kSync.written.length) console.error(`  已独占发布目标正文：${kSync.written.join('、')}`);
    if (kSync.reused.length) console.error(`  已保留现有目标正文：${kSync.reused.join('、')}`);
    if (kSync.cleaned.length) console.error(`  已清理已登记同字节旧源：${kSync.cleaned.join('、')}`);
    console.error('  请在编辑器打开当前清单，保留你的最新顺序与启停决定后按需追加以下条目，再重跑同一 --apply：');
    kSync.pending.forEach(p => console.error(`    - {path: ${yamlStr(p)}, enabled: true}`));
    process.exit(1);
  }
  if (dryRun) { console.log('[adapt-scan] 写前预检通过（dry-run，目标零字节写入）'); process.exit(0); }
  const written = [...kSync.written];
  const preState = await inspectAdaptState();
  if ((!preState.evalRes.complete || existsSync(join(TDIR, 'devops', '.adapt'))) && ensureAdaptDir()) {
    written.push('devops/.adapt/.gitignore');
  }
  const usage = await ensureUsage();
  console.log(written.length ? `[adapt-scan] 2.0 业务适配完成：写入 ${written.length} 个文件（${written.join('、')}）` : '[adapt-scan] 2.0 业务适配无变更（幂等重入，零写入）');
  if (kSync.cleaned.length) console.log(`[adapt-scan] 已验证并清理已迁入旧源 ${kSync.cleaned.length} 项（${kSync.cleaned.join('、')}）`);
  usage.lines.forEach(l => console.log(l));
  const followOk = await printFollowUp();
  process.exit(usage.ok && followOk ? 0 : 1);
}

// ── --check ───────────────────────────────────────────────────────────────
const bad = [];
const adaptation = targetAdaptation();
if (!existsSync(BIZ_MANIFEST)) bad.push(`② 目标没有 ${BIZ_KNOWLEDGE_MANIFEST}：跑 --apply 建立业务知识清单`);
else if (adaptation.error) bad.push(`② 业务知识清单不合法：${adaptation.error}`);
const entryEval = evaluatePluginEntries(adaptation);
for (const p of entryEval.problems) bad.push(`③ 宿主入口：${p}`);
const blocked = usageBlockedBy(TARGET);
if (blocked) bad.push(`④ 使用记录 ${USAGE.record} 被项目忽略规则挡住（冲突来源：${blocked}），影响：使用记录无法随普通 git add 入库；请由规则负责方调整，脚本不改写目标根 .gitignore`);
if (existsSync(join(TDIR, 'devops', '.adapt'))) {
  const adaptDirAbs = join(TDIR, 'devops', '.adapt');
  const adSt = lstatSync(adaptDirAbs);
  const ig = adaptIgnoreStatus(TARGET);
  if (adSt.isSymbolicLink() || !adSt.isDirectory()) {
    bad.push(`④ 插件临时工作目录 ${ig.adaptRel} 不是普通目录（拒绝链接或文件）`);
  } else {
    if (ig.tracked) bad.push(`④ 插件临时工作目录 ${ig.adaptRel} 存在已被 Git 跟踪的文件（${ig.trackedFiles.join('、')}）——请从索引移除`);
    if (!ig.ignored) bad.push(`④ 插件临时工作文件 ${ig.reviewPath} 未被 Git 有效忽略——请检查生效 .gitignore 规则或重跑 --apply`);
  }
}
const u = await usageWriter(BASE_DIR, 'inspect');
if (!u.ok) bad.push(`④ 使用记录：${(u.errors ?? []).join('；')}——缺了跑 --apply 建立；坏了修好后重验，不重置成空表`);
const kc = await knowledgeCheck();
if (kc.status !== 'PASS') bad.push(`⑤ 目标知识不可读：${kc.problems.join('；')}`);
const kMig = pendingKnowledgeState(adaptation.entries);
if (kMig.conflicts.length) bad.push(`⑤ 待迁旧知识或业务清单异常：${kMig.conflicts.join('；')}`);
if (kMig.pending.length) {
  bad.push(`⑤ 仍有 ${kMig.pending.length} 项合法旧知识未在 devops/knowledge/manifest.yaml 登记（${kMig.pending.join('、')}）——完成登记或显式停用后重跑 --apply 与 --check`);
}
const ad = adaptersStatus();
const adGap = adapterGap(ad);
if (adGap) bad.push(`⑥ ${adGap}`);
if (entryEval.warnings.length) console.log(`[adapt-scan] 宿主入口限制提示：${entryEval.warnings.join('；')}`);
if (bad.length) {
  console.error(`[adapt-scan] 核对不符 ${bad.length} 处：`);
  bad.forEach(b => console.error(`  ${b}`));
  process.exit(1);
}
console.log(`[adapt-scan] 核对通过（仅核安装结构、知识可读、无待登记旧知识与对接就位；不含游标签收）：2.0 插件布局与宿主入口成立 / 使用记录合法 / 目标知识可读 / 对接 ${ad.status}（${ad.dir}）`);
process.exit(0);
