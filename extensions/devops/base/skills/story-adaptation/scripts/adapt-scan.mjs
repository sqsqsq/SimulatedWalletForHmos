#!/usr/bin/env node
/**
 * story adapt —— 在已通过 Framework 原生安装 `<ext>/devops/` 的业务工程内完成知识适配、校验与游标记录。
 *
 * 所有权由目录表达：
 *   `<ext>/devops/base/`                   通用机制包（由 Framework 原生 `extension.ts install` 管理）
 *   `<ext>/devops/adapters/`               企业层，随完整包受管，这里只读
 *   `<ext>/devops/knowledge/manifest.yaml` 项目知识登记、启停、顺序和适配结论，归目标工程
 *   `<ext>/devops/.adapt/`                 本机临时工作目录（仅显式适配写入时按需创建并自带 `.gitignore=*`，不入 Git）
 *
 * 已适配 = 项目知识可读、没有待登记或冲突项、项目与企业两份知识摘要都与登记值一致。版本、入口桥和渠道脚本另行显示。
 *
 * 用法：node <ext>/devops/base/skills/story-adaptation/scripts/adapt-scan.mjs --apply|--check|--mark-adapted|--status [--target <工程根>]
 * 退出：0 通过，`--status` 给出状态即为 0 / 1 核对不符或写锁、变更中止 / 2 参数、布局或前置错误
 */
import { spawnSync } from 'node:child_process';
import { createHash } from 'node:crypto';
import {
  closeSync, existsSync, fsyncSync, linkSync, lstatSync, mkdirSync, openSync, readdirSync, readFileSync, realpathSync, renameSync, rmdirSync, rmSync, writeSync,
} from 'node:fs';
import { basename, dirname, join, relative, resolve, sep } from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';
import { evaluateDevopsEntries } from './entries.mjs';
import { adapterFiles } from './adapter-contract.mjs';
import { parseYaml } from '../../../hooks/shared/yaml.mjs';
import {
  activeKnowledge, isPackageVersion, KNOWLEDGE_SOURCES, parseKnowledgeManifest, projectKnowledgeRemains,
} from '../../../hooks/shared/knowledge.mjs';
import { listKnowledge } from '../../../hooks/shared/knowledge-task.mjs';

const shellArg = s => (process.platform === 'win32'
  ? `"${String(s).replace(/"/g, '\\"')}"`
  : `'${String(s).replace(/'/g, "'\\''")}'`);

const MODES = ['--apply', '--check', '--mark-adapted', '--status'];
const KNOWLEDGE = 'knowledge';
const DIGEST_RE = /^sha256:[a-f0-9]{16}$/;
const REVIEW_DIMENSIONS = ['granularity', 'fact_use', 'duplication', 'coding_boundary'];
const REVIEW_VERDICTS = ['PASS', 'WARN', 'FAIL', 'UNKNOWN', 'SKIP'];
const KNOWLEDGE_FORMS = { facts: ['facets', 'halves'], constraints: ['entries'], patterns: ['halves'] };

const argv = process.argv.slice(2);
const mode = MODES.find(m => argv.includes(m));
const opt = (k) => { const i = argv.indexOf(k); return i >= 0 ? argv[i + 1] : null; };
const die = (msg, code = 2, category = 'input') => {
  if (mode === '--status') console.log(JSON.stringify({ mode: 'status', error: { category, message: msg } }));
  else console.error(`[adapt-scan] ${msg}`);
  process.exit(code);
};

const unknown = argv.filter(a => a.startsWith('--') && ![...MODES, '--target', '--dry-run'].includes(a));
if (unknown.length) die(`不支持参数 ${unknown.join('、')}：只有 ${MODES.join(' / ')}、--target 与 --dry-run。安装与升级由 Framework 原生 extension.ts install 承担。目标零写入`);
if (!mode) die(`缺模式：${MODES.join(' | ')}`);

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
if (!isPackageVersion(PKG_VERSION)) {
  die(`插件清单 version 非法（须为数字版本或 -rc.N，如 1.0.0、1.0.0-rc.1）：${JSON.stringify(PKG_VERSION)}（${devopsManifest}）`, 2, 'package');
}
const OWNER_DIR = join(TDIR, 'devops');
const MANIFEST_REL = `${KNOWLEDGE_SOURCES.project}/manifest.yaml`;
const BIZ_MANIFEST = join(TDIR, ...MANIFEST_REL.split('/'));
const REVIEW_REL = 'devops/.adapt/knowledge-review.md';
const MANIFEST_LOCK = join(TDIR, 'devops', '.adapt', '.knowledge-manifest.lock');
const USAGE = JSON.parse(read(join(BASE_DIR, 'skills', 'story', 'contracts', 'usage.json')));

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

/**
 * 核本机独审报告。报告要写明对照的是哪一版企业知识，没有企业知识可以不写；企业知识读不全时 `enterpriseDigest` 为 undefined，不比。
 * `full` 时每份启用知识都要有一项；只因企业内容变化而复核时，`files` 只列受影响的项目知识，并写明影响结论（`impact`）。
 */
function validateReviewContent(content, { digest, files, full, impact, enterpriseDigest }) {
  const blocks = [...content.matchAll(/```ya?ml\r?\n([\s\S]*?)```/g)].map((m) => {
    try { return parseYaml(m[1], { projectRoot: TARGET })?.knowledge_review; } catch { return undefined; }
  }).filter(Boolean);
  if (blocks.length !== 1) return { status: 'invalid', problems: [`证据块要恰好一个 \`knowledge_review:\` YAML 块（现在 ${blocks.length} 个）`] };
  const r = blocks[0];
  if (typeof r.digest !== 'string' || !DIGEST_RE.test(r.digest)) {
    return { status: 'invalid', problems: [`报告的 digest「${r.digest ?? '（没写）'}」不合法，须为 sha256:<16位小写十六进制>`] };
  }
  if (r.digest !== digest) {
    return { status: 'stale', problems: [`报告审的是 ${r.digest}，当前知识是 ${digest}：知识或激活清单改过，对受影响的知识重审`] };
  }
  if (enterpriseDigest !== undefined && (r.enterprise_digest ?? null) !== enterpriseDigest) {
    return { status: 'stale', problems: [`报告没有对照当前企业知识（写的是 ${r.enterprise_digest ?? '（没写）'}，当前 ${enterpriseDigest ?? '没有企业知识'}）：按现在这一版重新对照`] };
  }
  const problems = [];
  if (impact && !r.enterprise_impact?.length) {
    problems.push('`enterprise_impact` 没写：变了哪些企业条目、哪些项目条目受影响、有没有没人落实的新要求和结论');
  }
  if (!Array.isArray(r.files)) problems.push('`files` 必须是列表（没有就写 `files: []`）');
  const rows = Array.isArray(r.files) ? r.files : [];
  const listed = rows.map(x => String(x?.path ?? ''));
  const twice = [...new Set(listed.filter((f, i) => listed.indexOf(f) !== i))];
  if (twice.length) problems.push(`同一份知识写了多项：${twice.join('、')}——一份一项，不让后一项盖住前一项`);
  const extra = listed.filter(f => !files.includes(f));
  if (extra.length) problems.push(`报告里有激活清单之外的条目：${extra.join('、')}`);
  if (full) problems.push(...files.filter(f => !listed.includes(f)).map(f => `${f}：报告里没有这一份`));
  for (const row of rows) {
    const lacking = REVIEW_DIMENSIONS.filter(d => !String(row?.[d]?.evidence ?? '').trim());
    if (lacking.length) problems.push(`${row?.path}：${lacking.join('、')} 没写证据`);
    for (const d of REVIEW_DIMENSIONS) {
      const v = String(row?.[d]?.verdict ?? '').trim().toUpperCase();
      if (!REVIEW_VERDICTS.includes(v)) problems.push(`${row?.path}：${d} 的结论「${row?.[d]?.verdict ?? ''}」不在 ${REVIEW_VERDICTS.join(' / ')} 里`);
      else if (!['PASS', 'WARN'].includes(v)) problems.push(`${row.path}：${d} 判 ${v}——${v === 'FAIL' ? '改完这份知识再审' : '没有审完，不算适配完成'}`);
    }
  }
  for (const key of ['blocking', 'unreviewed']) {
    if (!Array.isArray(r[key])) problems.push(`\`${key}\` 不是列表（没有就写空列表）`);
    else if (r[key].length) problems.push(`\`${key}\` 还有 ${r[key].length} 项：${r[key].map(x => (typeof x === 'string' ? x : JSON.stringify(x))).join('；')}`);
  }
  if (!String(r.executor ?? '').trim()) problems.push('`executor` 没写宿主返回的独立执行或会话引用');
  return problems.length ? { status: 'incomplete', problems } : { status: 'valid', executor: r.executor };
}

/**
 * 两处知识的状态、摘要，以及还缺哪种独审。
 * 企业知识读不全时算不出摘要（`enterprise_readable: false`），已登记的结论保持原样。
 */
function knowledgeState() {
  const { sources } = listKnowledge(TARGET);
  const [enterprise, project] = sources;
  const out = { sources, status: 'PASS', problems: [], files: [], digest: null, enterprise_digest: null, enterprise_readable: true, registered: {}, review: null };
  if (['partial', 'invalid'].includes(enterprise.state)) out.enterprise_readable = false;
  else if (enterprise.state === 'ok') out.enterprise_digest = knowledgeDigest(parseKnowledgeManifest(TARGET, 'enterprise').entries);
  if (project.state === 'absent') return { ...out, status: 'ABSENT', problems: ['还没有项目知识清单，不影响开始开发'] };
  const parsed = activeKnowledge(TARGET, 'project');
  out.problems = project.state === 'invalid' ? project.issues.map(i => `${i.path}：${i.message}`) : parsed.problems;
  if (!parsed.manifest) return { ...out, status: 'FAIL' };
  const { entries, ...registered } = parsed.manifest;
  Object.assign(out, {
    registered, digest: knowledgeDigest(entries), files: entries.filter(e => e.enabled).map(e => e.file),
    counts: Object.fromEntries(['facts', 'constraints', 'patterns'].map(k => [k, parsed[k].length])),
  });
  if (out.problems.length) return { ...out, status: 'FAIL' };
  out.review = knowledgeReview(out);
  return out;
}

function knowledgeReview({ digest, files, registered, enterprise_digest, enterprise_readable }) {
  const full = registered.reviewed_knowledge_digest !== digest;
  // 有过结论、企业内容后来变了，才要单独写明影响；首次适配本来就要对着企业清单逐份审
  const changed = enterprise_readable && registered.reviewed_enterprise_digest !== enterprise_digest;
  const impact = changed && registered.reviewed_knowledge_digest !== null;
  const base = { path: REVIEW_REL, needed: full || changed };
  const file = join(TDIR, ...REVIEW_REL.split('/'));
  const st = lstatSync(file, { throwIfNoEntry: false });
  let local = null;
  if (st) {
    local = st.isFile()
      ? { ...validateReviewContent(read(file), { digest, files, full, impact, enterpriseDigest: enterprise_readable ? enterprise_digest : undefined }), sha256: sha256Buf(readFileSync(file)) }
      : { status: 'invalid', problems: [`${REVIEW_REL} 不是普通文件（拒绝符号链接或目录）`] };
  }
  // 登记值一致就不需要本机报告，但不盖过对同一份知识刚给出的否定结论
  if (!base.needed && local?.status !== 'incomplete') return { ...base, status: 'valid', source: 'persisted' };
  if (!local) return { ...base, status: 'missing', source: 'none', problems: [`${REVIEW_REL} 不存在：还没有对当前内容的独立审查`] };
  return { ...base, source: 'local', ...local };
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

function syncBizKnowledgeManifest(dryRun = false) {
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
    let entries, manifestSha;
    try {
      manifestSha = sha256Buf(readFileSync(bizManifest));
      ({ entries } = parseKnowledgeManifest(TARGET, 'project'));
    } catch (e) {
      return { created: false, written: [], reused: [], pending: [], conflicts: [e.message], cleaned: [] };
    }
    inspectOrPublish(legacy.valid, !dryRun);
    let freshEntries = entries;
    if (!dryRun) {
      try {
        if (sha256Buf(readFileSync(bizManifest)) !== manifestSha) {
          freshEntries = parseKnowledgeManifest(TARGET, 'project').entries;
        }
      } catch (e) {
        return { created: false, written, reused, pending: [], conflicts: [...conflicts, e.message], cleaned: [] };
      }
    }
    const freshKnown = new Set(freshEntries.map(e => e.path.toLowerCase()));
    cleanupMigratedLegacy(freshKnown);
    const pending = [...new Set([...legacy.valid, ...scanKnowledgeDocs(bizRoot).valid])]
      .filter(p => !freshKnown.has(p.toLowerCase()) && !conflictPaths.has(p)).sort();
    return { created: false, written, reused, pending, conflicts, cleaned };
  };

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
  try { createdEntries = parseKnowledgeManifest(TARGET, 'project').entries; } catch (e) {
    return { created: false, written: [...written, 'devops/knowledge/manifest.yaml'], reused, pending: unconfirmed, conflicts: [e.message], cleaned: [] };
  }
  // 仅清理已有可靠旧登记且同字节迁入的旧源；未确认候选的旧源原样保留待确认
  cleanupMigratedLegacy(new Set(createdEntries.map(e => e.path.toLowerCase()).filter(p => priorKnown.has(p))));
  return { created: true, written: [...written, 'devops/knowledge/manifest.yaml'], reused, pending: unconfirmed, conflicts: [], cleaned };
}

/** 只比两份摘要：版本、入口桥和渠道脚本不参与。每个未完成原因配一条下一步。 */
function evaluateCompletion(k, sync) {
  const pendingReasons = [], nextActions = [];
  const todo = (reason, action) => { pendingReasons.push(reason); nextActions.push(action); };
  if (sync.conflicts.length) todo(`knowledge_migration_conflicts:${sync.conflicts.length}`, `先处理冲突，两份原件都留着：${sync.conflicts.join('；')}`);
  if (sync.pending.length) todo(`pending_knowledge_registration:${sync.pending.length}`, `在 ${MANIFEST_REL} 登记或显式停用：${sync.pending.join('、')}`);
  if (k.status === 'ABSENT') todo('knowledge:absent', '需要整理项目知识时运行 --apply 建立清单');
  else if (k.status !== 'PASS') todo('knowledge:invalid', `按 reference/knowledge-adaptation.md 修好项目知识后重跑 --check：${k.problems.join('；')}`);
  if (!k.enterprise_readable) {
    todo('enterprise_knowledge:unreadable', `企业知识读不全，暂不能对照，原有结论保留。请恢复完整包中的文件：${k.sources[0].issues.map(i => `${i.path}（${i.message}）`).join('；')}`);
  }
  if (k.review) {
    const { registered: old } = k;
    if (old.reviewed_knowledge_digest !== k.digest) pendingReasons.push(`reviewed_knowledge_digest:${old.reviewed_knowledge_digest}!=${k.digest}`);
    if (k.enterprise_readable && old.reviewed_enterprise_digest !== k.enterprise_digest) {
      todo(`reviewed_enterprise_digest:${old.reviewed_enterprise_digest}!=${k.enterprise_digest}`,
        `${old.reviewed_enterprise_digest ? '企业知识已更新，项目条目尚未对照' : '项目知识还没有对照过企业要求'}。拿${old.reviewed_enterprise_digest ? '变化的' : ''}企业条目对照全部项目知识${old.reviewed_enterprise_digest ? '，改了哪几条看版本库里 adapters/knowledge 的差异' : ''}`);
    }
    if (k.review.status !== 'valid') {
      todo(`knowledge_review:${k.review.status}`, `按 reference/knowledge-review.md 交独立审查，结论写入 ${REVIEW_REL}：${k.review.problems.join('；')}`);
    } else if (k.review.needed) nextActions.push('独审已对当前内容通过，运行 --mark-adapted 登记');
  }
  return { complete: !pendingReasons.length, pendingReasons, nextActions };
}

function ordinaryFileBuf(f, label, missingMsg = null, code = 1) {
  if (!existsSync(f)) die(missingMsg ?? `写前复核发现 ${label} 已消失：已停止写入，请重读后重试`, code);
  const st = lstatSync(f);
  if (st.isSymbolicLink() || !st.isFile()) die(`${label} 不是普通文件（拒绝链接或目录）`, code);
  return readFileSync(f);
}

/** 只改给定字段，注释、顺序和其他内容原样保留。值为 null 时删去该字段。 */
function patchBizManifestFields(rawText, updates) {
  const eol = rawText.includes('\r\n') ? '\r\n' : '\n', srcLines = rawText.replace(/\r?\n$/, '').split(/\r?\n/);
  const keys = Object.keys(updates), found = new Set(), out = [];
  const put = k => { if (updates[k] !== null) out.push(`${k}: ${JSON.stringify(updates[k])}`); };
  for (let i = 0; i < srcLines.length; i += 1) {
    const line = srcLines[i], hit = keys.find(k => new RegExp(`^${k}\\s*:`).test(line));
    if (!hit) { out.push(line); continue; }
    found.add(hit);
    put(hit);
    if (new RegExp(`^${hit}\\s*:\\s*([|>-][^#]*)?(?:#.*)?$`).test(line)) while (i + 1 < srcLines.length && /^[ \t]+\S/.test(srcLines[i + 1])) i += 1;
  }
  keys.filter(k => !found.has(k)).forEach(put);
  return `${out.join(eol)}${eol}`;
}

function installState() {
  try { return evaluateDevopsEntries(TARGET); } catch (e) {
    return { status: 'unverified', problems: [`${e.message}。${e.recovery ?? '按提示恢复后重跑同一命令'}`], warnings: [] };
  }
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

function inspectAdaptState() {
  const knowledge = knowledgeState();
  const sync = syncBizKnowledgeManifest(true);
  return { knowledge, sync, evalRes: evaluateCompletion(knowledge, sync) };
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

/** 登记适配结论：独占锁、写前与替换前各复核一次、原子替换、写后读回。没用到本机报告时 `preReviewBuf` 为 null。 */
function writeBizManifestCursor({ digest, enterprise_digest }, preManifestBuf, preReviewBuf) {
  const reviewFile = join(TDIR, ...REVIEW_REL.split('/'));
  const fields = { adapted_for: PKG_VERSION, reviewed_knowledge_digest: digest, reviewed_enterprise_digest: enterprise_digest };
  const recorded = doc => Object.entries(fields).every(([k, v]) => doc[k] === v);
  const preSha = sha256Buf(preManifestBuf);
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
    writeSync(lockFd, `${JSON.stringify({ pid: process.pid, startedAt: new Date().toISOString(), target: MANIFEST_REL })}\n`, 'utf8');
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
    const curBuf = ordinaryFileBuf(BIZ_MANIFEST, MANIFEST_REL);
    if (sha256Buf(curBuf) !== preSha) die(`${phase}复核发现 ${MANIFEST_REL} 已被修改：已停止写入并保留原件，请重新读取后重试`, 1);
    if (preReviewBuf && !preReviewBuf.equals(ordinaryFileBuf(reviewFile, REVIEW_REL))) die(`${phase}复核发现本机独审报告 ${REVIEW_REL} 已变更：已停止写入，请重跑 --status / --mark-adapted`, 1);
    const now = knowledgeState();
    if (now.digest !== digest || !now.enterprise_readable || now.enterprise_digest !== enterprise_digest) die(`${phase}复核发现知识正文或登记摘要已变化：已停止写入，请重新核对并独审`, 1);
    return { curBuf, registered: now.registered };
  };
  process.once('exit', cleanup);
  try {
    const { curBuf, registered } = verifyUnchanged('写前');
    const fp = syncBizKnowledgeManifest(true);
    if (fp.conflicts.length || fp.pending.length) die('写前复核发现新的待登记旧知识或清单冲突：已停止写入', 1);
    if (recorded(registered)) return { changed: false };
    const nextBuf = Buffer.from(patchBizManifestFields(curBuf.toString('utf8'), fields), 'utf8');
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
      die(`原子替换 ${MANIFEST_REL} 失败（${e?.message ?? e}）：已保留原件并清理临时文件，请排障后重试`, 1);
    }
    tmpPath = null;
    if (sha256Buf(ordinaryFileBuf(BIZ_MANIFEST, MANIFEST_REL)) !== nextSha) {
      die(`提交后复核发现 ${MANIFEST_REL} 内容与刚写入的游标不一致：请重新核对后重跑 --status / --mark-adapted`, 1);
    }
    const rb = parseKnowledgeManifest(TARGET, 'project');
    if (!recorded(rb) || knowledgeDigest(rb.entries) !== digest) {
      die(`写回读回校验失败：${MANIFEST_REL} 内容与预期不一致`, 1);
    }
    return { changed: true };
  } finally {
    process.off('exit', cleanup);
    cleanup();
  }
}

if (mode === '--status') {
  const { knowledge, sync, evalRes } = inspectAdaptState();
  const entries = installState();
  console.log(JSON.stringify({
    mode: 'status',
    package: { name: PKG_DOC.name ?? null, version: PKG_VERSION, description: PKG_DOC.description ?? null },
    adaptation_complete: evalRes.complete,
    pending_reasons: evalRes.pendingReasons,
    next_actions: evalRes.nextActions,
    knowledge,
    pending_knowledge_registration: sync.pending,
    knowledge_migration_conflicts: sync.conflicts,
    entries,
    adapters: adapterFiles(OWNER_DIR),
  }, null, 2));
  process.exit(0);
}

if (mode === '--mark-adapted') {
  if (existsSync(MANIFEST_LOCK)) failOnManifestLock();
  const refuse = (why, items) => die(`${why}，不登记：\n  ${items.join('\n  ')}`);
  const { knowledge, sync } = inspectAdaptState();
  if (knowledge.status === 'ABSENT') refuse('还没有项目知识清单', ['先用 --apply 建立']);
  if (sync.conflicts.length) refuse('旧知识或清单有冲突', sync.conflicts);
  if (sync.pending.length) refuse(`还有原件没有在 ${MANIFEST_REL} 登记或显式停用`, sync.pending);
  if (knowledge.status !== 'PASS') refuse('项目知识不能按当前协议加载', knowledge.problems);
  if (!knowledge.enterprise_readable) refuse('企业知识读不全，算不出对照摘要', knowledge.sources[0].issues.map(i => `${i.path}：${i.message}`));
  const { review } = knowledge;
  if (review.status !== 'valid') refuse(`知识独审未通过（${review.status}）`, [...review.problems, `当前摘要 ${knowledge.digest}，按 reference/knowledge-review.md 交独立审查`]);
  const preManifestBuf = ordinaryFileBuf(BIZ_MANIFEST, MANIFEST_REL);
  const preReviewBuf = review.source === 'local' ? ordinaryFileBuf(join(TDIR, ...REVIEW_REL.split('/')), REVIEW_REL) : null;
  if (preReviewBuf && sha256Buf(preReviewBuf) !== review.sha256) die(`${REVIEW_REL} 在核对期间变了，请重跑`, 1);
  const w = writeBizManifestCursor(knowledge, preManifestBuf, preReviewBuf);
  console.log(`[adapt-scan] ${review.source === 'local' ? '当次独审通过' : '知识没有变化，沿用已登记的结论'}，${w.changed ? '已写入' : '已一致零写入'} ${MANIFEST_REL}（adapted_for=${PKG_VERSION}，reviewed_knowledge_digest=${knowledge.digest}，reviewed_enterprise_digest=${knowledge.enterprise_digest ?? '没有企业知识'}）`);
  process.exit(0);
}

if (mode === '--apply') {
  const dryRun = argv.includes('--dry-run');
  if (!repoInfo(TARGET).ok) {
    die(`目标不在 git 仓库内：${TARGET}\n  这一次要同步项目知识清单与运行期忽略规则，没存档的改动被盖掉就找不回来了。`);
  }
  if (existsSync(MANIFEST_LOCK)) failOnManifestLock();
  if (!existsSync(BIZ_MANIFEST) && projectKnowledgeRemains(TARGET).tracked) {
    die(`项目知识清单 ${MANIFEST_REL} 不在，但版本库仍跟踪它：是丢了，不是没建过。请先从版本库恢复，不新建空清单盖过去`, 1);
  }
  const kSync = syncBizKnowledgeManifest(dryRun);
  if (kSync.conflicts.length) {
    if (kSync.cleaned.length) console.error(`[adapt-scan] 已验证并清理已迁入旧源 ${kSync.cleaned.length} 项（${kSync.cleaned.join('、')}）`);
    if (kSync.pending.length) console.error(`[adapt-scan] 另有 ${kSync.pending.length} 项原件待登记：${kSync.pending.join('、')}`);
    die(`停：项目知识清单或待迁文件存在异常：\n  ${kSync.conflicts.join('\n  ')}\n  冲突项原件均已保留，登记未改`, 2);
  }
  if (kSync.pending.length) {
    console.error(`[adapt-scan] 项目知识清单 ${extDir(TARGET)}/${MANIFEST_REL} ${kSync.created ? '已建立' : '保持原字节未覆盖'}，待知识维护者登记 ${kSync.pending.length} 项：`);
    if (kSync.written.length) console.error(`  已写入：${kSync.written.join('、')}`);
    if (kSync.reused.length) console.error(`  已保留现有目标正文：${kSync.reused.join('、')}`);
    if (kSync.cleaned.length) console.error(`  已清理已登记同字节旧源：${kSync.cleaned.join('、')}`);
    console.error('  请在编辑器打开当前清单，保留你的最新顺序与启停决定后按需追加以下条目，再重跑同一 --apply：');
    kSync.pending.forEach(p => console.error(`    - {path: ${yamlStr(p)}, enabled: true}`));
    process.exit(1);
  }
  if (dryRun) { console.log('[adapt-scan] 写前预检通过（dry-run，目标零字节写入）'); process.exit(0); }
  const written = [...kSync.written];
  const { knowledge, evalRes } = inspectAdaptState();
  if ((!evalRes.complete || existsSync(join(TDIR, 'devops', '.adapt'))) && ensureAdaptDir()) written.push('devops/.adapt/.gitignore');
  const usage = await ensureUsage();
  console.log(written.length ? `[adapt-scan] 写入 ${written.length} 个文件（${written.join('、')}）` : '[adapt-scan] 无变更（幂等重入，零写入）');
  if (kSync.cleaned.length) console.log(`[adapt-scan] 已验证并清理已迁入旧源 ${kSync.cleaned.length} 项（${kSync.cleaned.join('、')}）`);
  usage.lines.forEach(l => console.log(l));
  console.log(evalRes.complete ? '[adapt-scan] 项目知识已适配，没有待办' : `[adapt-scan] 下一步：\n  ${evalRes.nextActions.join('\n  ')}`);
  process.exit(usage.ok && knowledge.status === 'PASS' ? 0 : 1);
}

// ── --check ───────────────────────────────────────────────────────────────
const bad = [];
const { knowledge, sync } = inspectAdaptState();
if (knowledge.status === 'ABSENT') bad.push('还没有项目知识清单：跑 --apply 建立');
else if (knowledge.status !== 'PASS') bad.push(...knowledge.problems.map(p => `项目知识：${p}`));
bad.push(...sync.conflicts.map(c => `旧知识或清单冲突：${c}`));
if (sync.pending.length) bad.push(`还有 ${sync.pending.length} 项原件没有在 ${MANIFEST_REL} 登记或显式停用：${sync.pending.join('、')}`);
if (!knowledge.enterprise_readable) bad.push(...knowledge.sources[0].issues.map(i => `企业知识读不全：${i.path}：${i.message}`));
const blocked = usageBlockedBy(TARGET);
if (blocked) bad.push(`使用记录 ${USAGE.record} 被项目忽略规则挡住（冲突来源：${blocked}），影响：使用记录无法随普通 git add 入库；请由规则负责方调整，脚本不改写目标根 .gitignore`);
if (existsSync(join(TDIR, 'devops', '.adapt'))) {
  const adSt = lstatSync(join(TDIR, 'devops', '.adapt'));
  const ig = adaptIgnoreStatus(TARGET);
  if (adSt.isSymbolicLink() || !adSt.isDirectory()) {
    bad.push(`插件临时工作目录 ${ig.adaptRel} 不是普通目录（拒绝链接或文件）`);
  } else {
    if (ig.tracked) bad.push(`插件临时工作目录 ${ig.adaptRel} 存在已被 Git 跟踪的文件（${ig.trackedFiles.join('、')}）——请从索引移除`);
    if (!ig.ignored) bad.push(`插件临时工作文件 ${ig.reviewPath} 未被 Git 有效忽略——请检查生效 .gitignore 规则或重跑 --apply`);
  }
}
const u = await usageWriter(BASE_DIR, 'inspect');
if (!u.ok) bad.push(`使用记录：${(u.errors ?? []).join('；')}——缺了跑 --apply 建立；坏了修好后重验，不重置成空表`);
const install = installState();
if (install.problems.length) console.log(`[adapt-scan] 安装状态另有问题，不影响知识登记（${install.status}）：${install.problems.join('；')}`);
if (bad.length) {
  console.error(`[adapt-scan] 核对不符 ${bad.length} 处：`);
  bad.forEach(b => console.error(`  ${b}`));
  process.exit(1);
}
console.log('[adapt-scan] 核对通过：项目知识可读、没有待登记项、使用记录合法。独审与登记另看 --status，渠道脚本能不能用以实际取件、归档为准');
process.exit(0);
