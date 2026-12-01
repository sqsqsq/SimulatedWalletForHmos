#!/usr/bin/env node
/**
 * story adapt —— 在已解包 `<ext>/base/` 的业务工程内就地安装、升级、校验与记版本。
 *
 * 所有权由目录表达：
 *   `<ext>/base/`              通用机制包（整目录替换；含 `package-manifest.yaml` 与通用机制，不含业务成品样例）
 *   `<ext>/adapters/scripts/`  业务侧需求系统对接脚本，固定入口 `story.js`、`token.js`（脚本不覆盖）
 *   `<ext>/adapters/skills/`   业务侧可选环境技能（如 `feedback/SKILL.md`，缺件不阻塞适配）
 *   `<ext>/knowledge/`         业务侧知识（脚本不读不写；适配由模型按方法页从项目实际证据写）
 *   `<ext>/manifest.yaml`      运行时唯一清单：机制登记由 `base/package-manifest.yaml` 合并，`name`/`description`/业务 `provides.knowledge` 归目标
 *   `<ext>/devops/knowledge/manifest.yaml`  业务知识登记、适配游标 `adapted_for` 与持久审查摘要 `reviewed_knowledge_digest`，归目标
 *
 * 用法：node doc/extensions/devops/base/skills/story-adaptation/scripts/adapt-scan.mjs --apply|--check|--mark-adapted|--status [--target <工程根>]
 * 退出：0 通过 / 1 核对不符或清理失败 / 2 参数或前置错误
 */
import { spawnSync } from 'node:child_process';
import { createHash } from 'node:crypto';
import {
  closeSync, copyFileSync, existsSync, fsyncSync, linkSync, lstatSync, mkdirSync, openSync, readdirSync, readFileSync, realpathSync, renameSync, rmdirSync, rmSync, writeFileSync, writeSync,
} from 'node:fs';
import { createRequire } from 'node:module';
import { basename, dirname, join, relative, resolve, sep } from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';
import { loadNative } from '../../../hooks/shared/framework-access.mjs';
import { parseYaml, stringifyYaml } from '../../../hooks/shared/yaml.mjs';
import { BIZ_KNOWLEDGE_MANIFEST, KNOWLEDGE_SKILL_ENTRY, parseBizKnowledgeManifest } from '../../../hooks/shared/knowledge.mjs';
import { shellArg } from '../../story/scripts/core/story/drafts.mjs';
import { candidateProblems, entryCheck, entryMaterialize, entryPlan } from './entries.mjs';

const MODES = ['--prepare-init', '--check-base', '--apply', '--check', '--mark-adapted', '--status'];

const ADAPTERS = 'adapters', ADAPTER_SCRIPTS = 'adapters/scripts', ADAPTER_FEEDBACK = 'adapters/skills/feedback/SKILL.md', LEGACY_ADAPTERS = 'skills/story/scripts/adapters';
const KNOWN_ADAPTER_SCRIPTS = ['story.js', 'token.js', 'fetch.js', 'archive.js', 'restore.js', 'mcp.js', 'dirs.js'];
const LEGACY_DIRS = ['bridges', 'hooks', 'rules', 'skills'];
const RETIRED_STORY = new Set([
  'bridges/agents-skill-story.md', 'bridges/cac-command-story.md', 'bridges/claude-command-story.md', 'bridges/codex-skills-story.md', 'bridges/cursor-skill-story.md', 'bridges/opencode-skill-story.md',
  'hooks/shared/knowledge-use.mjs', 'hooks/shared/knowledge-use/document.mjs', 'hooks/shared/knowledge-use/projection.mjs', 'hooks/shared/knowledge-use/validation.mjs',
  'skills/story/AGENTS.section.md', 'skills/story/phases/spec.md', 'skills/story/rules/ar_design_init.md', 'skills/story/rules/scope_gate.md', 'skills/story/scripts/core/flow/submission.py', 'skills/story/scripts/core/story/review.mjs', 'skills/story/templates/plan-sections.md', 'skills/story/templates/spec-sections.md',
]);
const KNOWLEDGE = 'knowledge';
const CHANGES = 'skills/story-adaptation/reference/upgrade-changes.md';
const BLOCKS = ['知识', '对接层'];
const ADAPTATION = 'adaptation.yaml';
const ADAPTATION_KEYS = ['adapters', 'adapted_for'];
const DIGEST_RE = /^sha256:[a-f0-9]{16}$/;

const argv = process.argv.slice(2);
const mode = MODES.find(m => argv.includes(m));
const opt = (k) => { const i = argv.indexOf(k); return i >= 0 ? argv[i + 1] : null; };
const die = (msg, code = 2, category = 'input') => {
  if (mode === '--status') console.log(JSON.stringify({ mode: 'status', error: { category, message: msg } }));
  else console.error(`[adapt-scan] ${msg}`);
  process.exit(code);
};

const read = f => readFileSync(f, 'utf8');
const rel = (base, f) => relative(base, f).split(sep).join('/');
const lf = s => String(s ?? '').replace(/\r\n/g, '\n');

/** 从起点向上找含 framework.config.json 的仓库根。 */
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
const featuresDir = root => config(root)?.paths?.features_dir || 'doc/features';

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

function storyOwnedSet(tgtDoc) {
  const owned = new Set(RETIRED_STORY);
  for (const p of walk(BASE_DIR)) if (/^(?:hooks|rules|skills)\//.test(p)) { owned.add(p); owned.add(`base/${p}`); if (p.startsWith('hooks/') && p.endsWith('/author.md')) owned.add(p.replace(/\.md$/, '.mjs')); }
  for (const b of tgtDoc?.provides?.bridges ?? []) if (b?.source) owned.add(String(b.source).trim());
  return owned;
}

function manifestRefs(doc) {
  const refs = new Set();
  const add = v => { if (typeof v === 'string' && v.trim()) refs.add(v.trim()); };
  for (const a of Object.values(doc?.provides?.skill_assets ?? {})) Object.values(a ?? {}).forEach(add);
  for (const e of Object.values(doc?.provides?.hooks ?? {})) for (const l of Object.values(e ?? {})) (l ?? []).forEach(add);
  for (const c of Object.values(doc?.provides?.capabilities ?? {})) add(c?.provider);
  Object.values(doc?.provides?.phase_rules_overlays ?? {}).forEach(add);
  for (const s of Object.values(doc?.phase_bindings ?? {})) for (const l of Object.values(s ?? {})) (l ?? []).forEach(b => add(b?.ref));
  return refs;
}

const sha16 = text => createHash('sha256').update(text, 'utf8').digest('hex').slice(0, 16);
const bizSkillsOf = doc => (Array.isArray(doc?.provides?.skills) ? doc.provides.skills : [])
  .filter(s => typeof s === 'string' && !PKG_SKILLS.includes(s) && s !== 'story-knowledge');

const legacyPreimages = (strict = false) => { const f = join(BASE_DIR, 'skills', 'story-adaptation', 'contracts', 'legacy-preimages.json'); return existsSync(f) ? new Set(JSON.parse(read(f)).digests ?? []) : (strict ? die(`包缺少旧版前像清单：${f}`, 2, 'package') : new Set()); };

function legacyState(tgtDoc, bizRefs) {
  const pre = legacyPreimages();
  const owned = storyOwnedSet(tgtDoc), bizDirs = bizSkillsOf(tgtDoc).map(s => `skills/${s}/`), retireOwn = [], modifiedOwn = [], unknownLegacy = [];
  for (const relPath of LEGACY_DIRS.flatMap(d => walk(join(TDIR, d)).map(p => `${d}/${p}`))) {
    if (relPath.startsWith(`${LEGACY_ADAPTERS}/`)) { retireOwn.push(relPath); continue; }
    const body = lf(read(join(TDIR, ...relPath.split('/')))), cur = join(BASE_DIR, ...relPath.split('/'));
    if (pre.has(sha16(`${relPath}\0${body}`)) || (existsSync(cur) && sha16(body) === sha16(lf(read(cur))))) retireOwn.push(relPath);
    else if (owned.has(relPath)) modifiedOwn.push(relPath);
    else if (!bizRefs.has(relPath) && !bizDirs.some(d => relPath.startsWith(d))) unknownLegacy.push(relPath);
  }
  return { owned, retireOwn, modifiedOwn, unknownLegacy };
}

function manifestConflicts(pkg, tgt, owned) {
  const out = [];
  const check = (p, q, label) => { if (q && p !== q && !owned.has(String(p ?? '').trim())) out.push(`${label}：目标 ${p} 与包 ${q} 同键异主`); };
  for (const [ph, p] of Object.entries(tgt.provides?.phase_rules_overlays ?? {})) check(p, pkg.provides?.phase_rules_overlays?.[ph], `provides.phase_rules_overlays.${ph}`);
  for (const [s, m] of Object.entries(tgt.provides?.skill_assets ?? {}))
    for (const [k, v] of Object.entries(m ?? {})) check(v, pkg.provides?.skill_assets?.[s]?.[k], `provides.skill_assets.${s}.${k}`);
  return out;
}

function checkBaseReplace(extRel) {
  const dirty = dirtyPaths(TARGET).filter(p => p === `${extRel}/base` || p.startsWith(`${extRel}/base/`));
  if (dirty.length) die(`停：目标 ${extRel}/base/ 有 ${dirty.length} 处未提交改动，拒绝覆盖：\n  ${dirty.join('\n  ')}`, 2);
  const root = join(TDIR, 'base', 'examples'), bad = [];
  const scan = (dir, pre) => {
    const st = lstatSync(dir);
    if (st.isSymbolicLink() || !st.isDirectory()) { bad.push(`${extRel}/${rel(TDIR, dir)}`); return; }
    for (const e of readdirSync(dir, { withFileTypes: true })) {
      const abs = join(dir, e.name), r = rel(TDIR, abs);
      if (e.isSymbolicLink() || (!e.isFile() && !e.isDirectory())) bad.push(`${extRel}/${r}`);
      else if (e.isDirectory()) scan(abs, pre);
      else if (!pre.has(sha16(`${r}\0${lf(read(abs))}`))) bad.push(`${extRel}/${r}`);
    }
  };
  try { lstatSync(root); scan(root, legacyPreimages(true)); } catch (e) { if (e?.code !== 'ENOENT') die(`旧 base/examples 枚举或读取失败（${e.message}）：挂起覆盖，目标一个字节未写`, 2); }
  if (bad.length) die(`停：旧 base/examples/ 含 ${bad.length} 处未归属或已改动文件，拒绝覆盖：\n  ${bad.join('\n  ')}\n  请移出或删除后再导入。目标一个字节未写`, 2);
}

/** 合成运行时唯一根 manifest：按真实所有权合并本包机制，保留目标身份、业务 knowledge 与业务自定义登记，同步退出被接替的旧技能绑定。 */
function composeManifest(pkgText, tgtText, identity) {
  const pkg = parseYaml(pkgText) ?? {};
  const tgt = tgtText ? (parseYaml(tgtText) ?? {}) : {};
  const owned = storyOwnedSet(tgt);
  const isStoryReg = p => owned.has(String(p ?? '').trim());
  const isStoryBind = b => isStoryReg(b?.ref) || (b?.kind === 'skill' && (PKG_SKILLS.includes(String(b?.ref ?? '')) || b?.ref === 'story-knowledge'));
  const bizSkills = bizSkillsOf(tgt);
  const name = typeof tgt.name === 'string' && tgt.name.trim() ? tgt.name.trim() : identity.name;
  const description = typeof tgt.description === 'string' && tgt.description.trim()
    ? tgt.description.trim() : identity.description;
  const provides = pkg.provides ?? {};
  const entry = provides.knowledge_entry;
  const rawBiz = Array.isArray(tgt.provides?.knowledge) ? tgt.provides.knowledge : [];
  const biz = rawBiz.filter((item) => {
    const p = typeof item === 'string' ? item.trim() : String(item?.path ?? '').trim();
    return p && p !== KNOWLEDGE_SKILL_ENTRY && p !== 'skills/story-knowledge/SKILL.md';
  });
  const merge2 = (pkgObj, tgtObj, fn) => {
    const res = {};
    for (const [src, own] of [[pkgObj, true], [tgtObj, false]]) {
      for (const [k1, sub] of Object.entries(src ?? {})) for (const [k2, val] of Object.entries(sub ?? {})) fn(res, k1, k2, val, own);
    }
    return res;
  };
  const skillAssets = merge2(provides.skill_assets, tgt.provides?.skill_assets, (r, s, k, v, own) => {
    if (own || (!isStoryReg(v) && !(r[s] && k in r[s]))) (r[s] ??= {})[k] = v;
  });
  const hooks = merge2(provides.hooks, tgt.provides?.hooks, (r, ph, ev, list, own) => {
    const kept = (list ?? []).filter(p => own || !isStoryReg(p));
    if (kept.length) (r[ph] ??= {})[ev] = [...new Set([...(r[ph]?.[ev] ?? []), ...kept])];
  });
  const overlays = { ...Object.fromEntries(Object.entries(tgt.provides?.phase_rules_overlays ?? {}).filter(([, p]) => !isStoryReg(p))), ...(provides.phase_rules_overlays ?? {}) };
  const bindings = merge2(pkg.phase_bindings, tgt.phase_bindings, (r, ph, sl, items, own) => {
    const kept = (items ?? []).filter(b => own || !isStoryBind(b));
    if (!kept.length) return;
    const cur = (r[ph] ??= {})[sl] ?? [];
    for (const b of kept) if (!cur.some(x => x.kind === b.kind && x.ref === b.ref)) cur.push(b);
    r[ph][sl] = cur;
  });
  const verComments = [];
  if (tgtText) {
    const lines = tgtText.split(/\r?\n/);
    const at = lines.findIndex(l => /^version\s*:/.test(l));
    for (let i = at - 1; i >= 0 && lines[i].trimStart().startsWith('#'); i -= 1) verComments.unshift(lines[i]);
  }
  const out = [
    `schema_version: ${JSON.stringify(String(pkg.schema_version ?? '1.1'))}`,
    `name: ${name}`,
    ...verComments,
    `version: ${JSON.stringify(String(pkg.version ?? ''))}`,
    `description: ${description}`,
    'provides:',
  ];
  if (bizSkills.length) {
    out.push('  skills:');
    for (const s of bizSkills) out.push(`    - ${yamlStr(s)}`);
  }
  if (Object.keys(skillAssets).length) {
    out.push('  skill_assets:');
    for (const [sid, assets] of Object.entries(skillAssets)) {
      out.push(`    ${sid}:`);
      for (const [k, v] of Object.entries(assets ?? {})) out.push(`      ${k}: ${v}`);
    }
  }
  out.push('  knowledge:');
  if (entry?.path) {
    out.push(`    - path: ${entry.path}`, `      summary: ${entry.summary}`, `      audience: [${(entry.audience ?? []).join(', ')}]`);
  }
  for (const item of biz) {
    if (typeof item === 'string') out.push(`    - ${item.trim()}`);
    else if (item && typeof item === 'object') {
      out.push(`    - path: ${String(item.path).trim()}`);
      if (item.summary !== undefined) out.push(`      summary: ${yamlStr(item.summary)}`);
      if (Array.isArray(item.audience)) out.push(`      audience: [${item.audience.join(', ')}]`);
      else if (item.audience) out.push(`      audience: ${item.audience}`);
    }
  }
  if (Object.keys(hooks).length) {
    out.push('  hooks:');
    for (const [phase, events] of Object.entries(hooks)) {
      out.push(`    ${phase}:`);
      for (const [ev, list] of Object.entries(events ?? {})) {
        out.push(`      ${ev}:`);
        for (const p of list ?? []) out.push(`        - ${p}`);
      }
    }
  }
  if (Object.keys(overlays).length) {
    out.push('  phase_rules_overlays:');
    for (const [phase, p] of Object.entries(overlays)) out.push(`    ${phase}: ${p}`);
  }
  const STD_PROV = new Set(['skills', 'bridges', 'skill_assets', 'knowledge', 'hooks', 'phase_rules_overlays']);
  for (const [k, v] of Object.entries(tgt.provides ?? {})) {
    if (!STD_PROV.has(k) && v !== undefined) {
      for (const line of stringifyYaml({ [k]: v }).trimEnd().split(/\r?\n/)) out.push(`  ${line}`);
    }
  }
  if (Object.keys(bindings).length) {
    out.push('phase_bindings:');
    for (const [phase, slots] of Object.entries(bindings)) {
      out.push(`  ${phase}:`);
      for (const [slot, items] of Object.entries(slots ?? {})) {
        out.push(`    ${slot}:`);
        for (const b of items ?? []) out.push(`      - {kind: ${b.kind}, ref: ${b.ref}}`);
      }
    }
  }
  const STD_TOP = new Set(['schema_version', 'name', 'version', 'description', 'provides', 'phase_bindings', 'adapters', 'adapted_for']);
  for (const [k, v] of Object.entries(tgt)) {
    if (!STD_TOP.has(k) && v !== undefined) out.push(stringifyYaml({ [k]: v }).trimEnd());
  }
  return `${out.join('\n')}\n`;
}

function manifestValue(manifestText, key) {
  try {
    const v = parseYaml(manifestText)?.[key];
    return typeof v === 'string' ? v : null;
  } catch {
    return null;
  }
}

function freshIdentity(root) {
  const project = config(root)?.project_name || '目标工程';
  return {
    name: slugOf(project),
    description: `${project} 的实例扩展包（story 需求流程 + 三类知识 + 生命周期钩子）`,
  };
}

const SLUG = /^[a-z][a-z0-9_-]*$/;

function slugOf(project) {
  const s = String(project).replace(/([a-z0-9])([A-Z])/g, '$1-$2').toLowerCase()
    .replace(/[^a-z0-9_-]+/g, '-').replace(/^[-_]+|[-_]+$/g, '');
  return SLUG.test(s) ? s : 'story-extension';
}

function parseAdaptation(file) {
  const doc = parseYaml(read(file));
  if (!doc || typeof doc !== 'object' || Array.isArray(doc)) throw new Error(`${file} 要是映射`);
  for (const k of Object.keys(doc)) if (!ADAPTATION_KEYS.includes(k)) throw new Error(`${file} 有不认识的键：${k}`);
  for (const k of ADAPTATION_KEYS) {
    if (doc[k] !== undefined && typeof doc[k] !== 'string') throw new Error(`${file} 的 ${k} 要是字符串`);
  }
  return doc;
}

function targetAdaptation(ownerDir, tdir, tgtManifestFile, isPlugin20) {
  if (isPlugin20) {
    const bizFile = join(tdir, ...BIZ_KNOWLEDGE_MANIFEST.split('/'));
    if (!existsSync(bizFile)) return { doc: {}, entries: null, text: null, error: null };
    try {
      const p = parseBizKnowledgeManifest(TARGET, tdir, bizFile);
      const doc = Object.fromEntries([['adapted_for', p.adapted_for], ['reviewed_knowledge_digest', p.reviewed_knowledge_digest], ['adapters', p.adapters]].filter(([, v]) => v !== null));
      return { doc, entries: p.entries, text: null, error: null };
    } catch (e) { return { doc: {}, entries: null, text: null, error: e.message }; }
  }
  const file = join(ownerDir, ADAPTATION), legacy = {};
  if (existsSync(tgtManifestFile)) {
    for (const k of ADAPTATION_KEYS) { const v = manifestValue(read(tgtManifestFile), k); if (v !== null) legacy[k] = v; }
  }
  if (existsSync(file)) {
    let doc;
    try { doc = parseAdaptation(file); } catch (e) { return die(e.message); }
    const clash = ADAPTATION_KEYS.filter(k => legacy[k] !== undefined && doc[k] !== undefined && legacy[k] !== doc[k]);
    if (clash.length) die(`旧 manifest 与 ${ADAPTATION} 的 ${clash.join('、')} 不一致：先定用哪一个，再升级`);
    return { doc, entries: null, text: null, error: null };
  }
  const keys = ADAPTATION_KEYS.filter(k => legacy[k] !== undefined);
  return { doc: legacy, entries: null, text: keys.length ? `${keys.map(k => `${k}: ${JSON.stringify(legacy[k])}`).join('\n')}\n` : '{}\n', error: null };
}

function missingGitignoreLines(root) {
  const fd = featuresDir(root);
  const [dir, name] = [dirname(USAGE.record), basename(USAGE.record)];
  const wants = [[`${fd}/**/AR/story-src/drafts/`, `${fd}/_probe/AR/story-src/drafts/x.md`],
    [`${fd}/**/${USAGE.input_file}`, `${fd}/_probe/${USAGE.input_file}`],
    [`${fd}/${USAGE.state_file}*`, `${fd}/${USAGE.state_file}`],
    [`/${USAGE.record}.lock`, `${USAGE.record}.lock`], [`/${dir}/.${name}.*.tmp`, `${dir}/.${name}.1.tmp`]];
  const f = join(root, '.gitignore');
  const have = existsSync(f) ? read(f).split(/\r?\n/).map(l => l.trim()) : [];
  return wants.filter(([want, probe]) => !have.includes(want)
    && !git(root, ['check-ignore', '-q', '--no-index', probe]).ok).map(([want]) => want);
}

function blockedByGitignore(root, relPath) {
  const r = git(root, ['check-ignore', '-v', '--no-index', relPath]);
  const rule = r.ok ? r.out.trim().split('\t')[0] : '';
  return rule.split(':').slice(2).join(':').startsWith('!') ? '' : rule;
}

function usageBlockedBy(root) {
  return blockedByGitignore(root, USAGE.record);
}

async function usageWriter(baseRootDir, action) {
  const bridge = join(baseRootDir, 'hooks', 'shared', 'usage.mjs');
  if (!existsSync(bridge)) return { ok: false, errors: [`没有使用记录桥接 ${relative(TARGET, bridge)}`] };
  process.env.PYTHONDONTWRITEBYTECODE = '1';
  try {
    return (await import(pathToFileURL(bridge).href)).recordUsage(TARGET, action);
  } catch (e) {
    return { ok: false, errors: [`使用记录桥接加载失败（${e?.message ?? e}）`] };
  }
}

async function ensureUsage() {
  const r = await usageWriter(BASE_DIR, 'ensure');
  const still = usageBlockedBy(TARGET);
  const lines = [];
  if (r.ok) {
    lines.push(r.changed
      ? `[adapt-scan] 已建立使用记录 ${USAGE.record}（schema ${USAGE.schema}，还没有需求）：它归目标，与这次升级改动一起提交`
      : `[adapt-scan] 使用记录 ${USAGE.record} 已在且合法，保留未动`);
  } else {
    lines.push(`[adapt-scan] 使用记录 ${USAGE.record} 没有建立（${(r.errors ?? []).join('；')}）。机制文件已按上面写完，不用重跑 --apply；`
      + '修好原因后只补这一份（下面一行原样复制，在哪个目录跑都行，-B 不留字节码），补完再跑 --check：');
    lines.push(`  echo '{"action":"ensure"}' | python -B ${shellArg(join(BASE_DIR, 'skills', 'story', 'scripts', 'core', 'usage.py'))}`
      + ` --project-root ${shellArg(TARGET)}`);
  }
  if (still) {
    lines.push(`[adapt-scan] ${USAGE.record} 仍被 ${still} 挡住，使用记录进不了库：`
      + '放行它的父路径与这个文件（其余过程目录保持忽略），或按规则来源找它的维护者；未解决前适配不算完成');
  }
  return { ok: r.ok && !still, lines };
}

function git(root, args) {
  const r = spawnSync('git', ['-C', root, '-c', 'core.quotepath=false', ...args], { encoding: 'utf8' });
  return { ok: r.status === 0, out: r.stdout || '', err: (r.stderr || '').trim() };
}

/** 支持 Git 仓根与仓内子工程（如 repo/apps/pay）：用 Git 顶层加工程相对写面归一路径，兄弟子工程不参与。 */
function repoInfo(root) {
  const r = git(root, ['rev-parse', '--show-toplevel']);
  if (!r.ok) return { ok: false, gitTop: null, prefix: '' };
  const gitTop = resolve(r.out.trim());
  const p = rel(gitTop, resolve(root));
  if (p.startsWith('..')) return { ok: false, gitTop: null, prefix: '' };
  return { ok: true, gitTop, prefix: p === '.' ? '' : p };
}

function dirtyPaths(root) {
  const info = repoInfo(root);
  if (!info.ok) return [];
  const r = git(info.gitTop, ['status', '--porcelain', '-uall']);
  if (!r.ok) die(`git 状态检查失败（${r.err}）：挂起覆盖，目标一个字节未写`, 2);
  const all = r.out.split(/\r?\n/).filter(Boolean)
    .map(l => l.slice(3).split(' -> ').pop().replace(/^"|"$/g, ''));
  if (!info.prefix) return all;
  const head = `${info.prefix}/`;
  return all.filter(p => p.startsWith(head)).map(p => p.slice(head.length));
}

function adaptersStatus() {
  const ownScripts = join(OWNER_DIR, ...ADAPTER_SCRIPTS.split('/'));
  const legScripts = join(TDIR, ...ADAPTER_SCRIPTS.split('/'));
  const useOwn = !IS_PLUGIN_20 || existsSync(ownScripts) || !existsSync(legScripts);
  const dir = useOwn ? ownScripts : legScripts;
  const relDir = useOwn && IS_PLUGIN_20 ? `devops/${ADAPTER_SCRIPTS}` : ADAPTER_SCRIPTS;
  const story = existsSync(join(dir, 'story.js')), token = existsSync(join(dir, 'token.js'));
  const feedback = existsSync(join(OWNER_DIR, ...ADAPTER_FEEDBACK.split('/')))
    || (IS_PLUGIN_20 && existsSync(join(TDIR, ...ADAPTER_FEEDBACK.split('/'))));
  const status = story && token ? 'present' : story || token ? 'partial' : 'missing';
  return { dir: `${extDir(TARGET)}/${relDir}`, story, token, feedback, status };
}

function adapterGap(ad = adaptersStatus()) {
  if (ad.story && ad.token) return null;
  const miss = [!ad.story && 'story.js', !ad.token && 'token.js'].filter(Boolean);
  return `对接层未就位（${ad.status}，${ad.dir} 缺 ${miss.join('、')}）——补齐对接文件并核验`;
}

let tsParser;
/** 复用目标 framework/harness 的 TypeScript AST 解析器提取真实 JS/ESM 相对模块依赖与无法静态确定的动态引用。 */
function relativeModuleSpecs(filePath, src) {
  const ts = (tsParser ??= createRequire(join(TARGET, 'framework', 'harness', 'package.json'))('typescript')), sf = ts.createSourceFile(filePath, src, ts.ScriptTarget.Latest, false, ts.ScriptKind.JS), specs = [], unresolved = [];
  const visit = n => { const dyn = ts.isCallExpression(n) && (n.expression.kind === ts.SyntaxKind.ImportKeyword || (ts.isIdentifier(n.expression) && n.expression.text === 'require')); const s = (ts.isImportDeclaration(n) || ts.isExportDeclaration(n)) ? n.moduleSpecifier : dyn ? n.arguments[0] : null; if (s && ts.isStringLiteralLike(s)) { if (s.text.startsWith('.')) specs.push(s.text); } else if (dyn) unresolved.push(s ? s.getText(sf).replace(/\s+/g, ' ').slice(0, 80) : '<empty>'); ts.forEachChild(n, visit); };
  return (visit(sf), { specs, unresolved });
}

/** 仅收平铺 adapters/ 中有迁移依据的需求系统脚本组（入口及其本地相对依赖），不波及未知自有文件或 skills/。 */
function flatAdapterScripts(dir) {
  const seen = new Set(), q = [], badDeps = [], isFile = f => existsSync(f) && lstatSync(f).isFile();
  const add = r => { const n = r.replace(/\\/g, '/').replace(/^\.\//, ''); if (n && !n.startsWith('..') && !/^(?:scripts|skills|node_modules)\//.test(n) && !seen.has(n) && isFile(join(dir, ...n.split('/')))) { seen.add(n); q.push(n); } };
  KNOWN_ADAPTER_SCRIPTS.forEach(add);
  for (let cur; (cur = q.shift());) if (/\.[cm]?js$/i.test(cur)) {
    let parsed; try { parsed = relativeModuleSpecs(cur, read(join(dir, ...cur.split('/')))); } catch (e) { badDeps.push(`${ADAPTERS}/${cur}（依赖解析器不可用：${e.message}）`); continue; }
    for (const u of parsed.unresolved) badDeps.push(`${ADAPTERS}/${cur} → ${u}（动态模块引用无法静态确定随迁归属，已保全原件；请由对接拥有者将完整脚本组移入 ${ADAPTER_SCRIPTS}/ 后再升级）`);
    for (const spec of parsed.specs) {
      const hit = ['', '.js', '.mjs', '.cjs', '.json', '/index.js', '/index.mjs'].map(e => `${resolve(dirname(join(dir, ...cur.split('/'))), spec)}${e}`).find(isFile), r = hit ? rel(dir, hit) : null;
      if (r && !r.startsWith('..') && !/^(?:scripts|skills|node_modules)\//.test(r)) add(r);
      else badDeps.push(`${ADAPTERS}/${cur} → ${spec}（静态相对依赖无法随脚本组迁入 ${ADAPTER_SCRIPTS}/）`);
    }
  }
  return { files: [...seen].sort(), badDeps };
}

function planAdapterMigration() {
  const copy = [], removeFlat = [], conflicts = [], byRel = new Map(), eq = (a, b) => readFileSync(a).equals(readFileSync(b));
  const add = (p, srcAbs, srcRel, isFlat) => { const prev = byRel.get(p); if (!prev) byRel.set(p, { srcAbs, srcRel, isFlat }); else if (!eq(prev.srcAbs, srcAbs)) conflicts.push(`${ADAPTER_SCRIPTS}/${p}（两处旧源 ${prev.srcRel} 与 ${srcRel} 内容不同）`); else if (isFlat) removeFlat.push(srcRel); };
  const legacy = join(TDIR, ...LEGACY_ADAPTERS.split('/')), flatDir = join(TDIR, ADAPTERS), dstRoot = join(TDIR, ...ADAPTER_SCRIPTS.split('/'));
  if (existsSync(legacy)) walk(legacy).forEach(p => add(p, join(legacy, ...p.split('/')), `${LEGACY_ADAPTERS}/${p}`, false));
  if (existsSync(flatDir)) { const flat = flatAdapterScripts(flatDir); conflicts.push(...flat.badDeps); flat.files.forEach(p => add(p, join(flatDir, ...p.split('/')), `${ADAPTERS}/${p}`, true)); }
  for (const [p, { srcAbs, srcRel, isFlat }] of byRel) {
    const dst = join(dstRoot, ...p.split('/'));
    if ([...byRel.keys()].some(o => o.startsWith(`${p}/`))) conflicts.push(`${ADAPTER_SCRIPTS}/${p}（与同批子路径目标冲突）`);
    for (let anc = dirname(dst); anc.length >= flatDir.length; anc = dirname(anc)) if (existsSync(anc) && (lstatSync(anc).isSymbolicLink() || !lstatSync(anc).isDirectory())) conflicts.push(`${ADAPTER_SCRIPTS}/${p}（目标父路径 ${rel(TDIR, anc)} 已被非目录占用）`);
    if (!existsSync(dst)) { copy.push({ rel: p, srcAbs }); if (isFlat) removeFlat.push(srcRel); }
    else if (lstatSync(dst).isSymbolicLink() || !lstatSync(dst).isFile()) conflicts.push(`${ADAPTER_SCRIPTS}/${p}（目标路径已被非普通文件占用）`);
    else if (eq(srcAbs, dst)) { if (isFlat) removeFlat.push(srcRel); }
    else conflicts.push(`${ADAPTER_SCRIPTS}/${p}（与旧 ${srcRel} 内容不同）`);
  }
  return { copy, removeFlat, conflicts: [...new Set(conflicts)] };
}

function pruneEmpty(dir, dropPycache = false) {
  if (!existsSync(dir)) return;
  for (const e of readdirSync(dir, { withFileTypes: true })) {
    const p = join(dir, e.name);
    if (e.isDirectory()) {
      if (dropPycache && e.name === '__pycache__') rmSync(p, { recursive: true, force: true });
      else pruneEmpty(p, dropPycache);
    }
  }
  if (!readdirSync(dir).length) rmdirSync(dir);
}

const SCRIPT_BASE = resolve(dirname(fileURLToPath(import.meta.url)), '..', '..', '..');
if (!mode) die(`缺模式：${MODES.join(' | ')}`);
if (argv.includes('--package')) {
  die('本版采用业务工程内就地适配，已退出跨工程 --package 参数：请把 base/ 解包到目标工程 <ext>/base/ 后直接运行其中的 adapt-scan.mjs', 2);
}
const TARGET = opt('--target') ? findRoot(opt('--target')) : findRoot(SCRIPT_BASE);
if (!TARGET) {
  die(`找不到业务工程根（向上未找到 framework.config.json）：${opt('--target') ?? SCRIPT_BASE}；`
    + '空仓首次接入请先执行 framework-init CREATE，或按首装最小根清单写入 docs.post_check 后再初始化', 2, 'config');
}
const TDIR = join(TARGET, ...extDir(TARGET).split('/'));
const BASE_DIR = opt('--source-base') ? resolve(opt('--source-base'))
  : (opt('--target')
    ? (existsSync(join(TDIR, 'devops', 'base')) ? join(TDIR, 'devops', 'base')
      : existsSync(join(TDIR, 'base')) ? join(TDIR, 'base') : SCRIPT_BASE)
    : SCRIPT_BASE);
const pkgManifest = existsSync(join(dirname(BASE_DIR), 'manifest.yaml'))
  ? join(dirname(BASE_DIR), 'manifest.yaml')
  : join(BASE_DIR, 'package-manifest.yaml');
if (!existsSync(pkgManifest)) die(`机制包缺少插件 manifest.yaml 或历史 package-manifest.yaml：${pkgManifest}`, 2, 'package');
if (mode === '--check-base') { if (!repoInfo(TARGET).ok) die(`目标不在 git 仓库内：${TARGET}`, 2); checkBaseReplace(extDir(TARGET)); process.exit(0); }

const harness = join(TARGET, 'framework', 'harness');
const yamlPkg = join(harness, 'node_modules', 'yaml');
if (!existsSync(join(harness, 'package.json'))) {
  console.error(`[adapt-scan] 目标还没有 ${relative(TARGET, harness)}：扩展的门禁要在接入 framework 并装好 harness 依赖之后才能跑`);
} else if (!existsSync(yamlPkg)) {
  die(`目标的 framework harness 还没装依赖（缺 ${relative(TARGET, yamlPkg)}）：`
    + '先在目标里跑 `cd framework/harness && npm install`，再 --apply / --check', 2, 'dependency');
}

const USAGE = JSON.parse(read(join(BASE_DIR, 'skills', 'story', 'contracts', 'usage.json')));
const HOOKS_OFF = config(TARGET)?.lifecycle_hooks_enabled === false
  ? '[adapt-scan] 采集限制：目标 framework.config.json 的 lifecycle_hooks_enabled 是 false，Framework 不执行扩展的阶段钩子，'
    + `直接走 Framework 阶段的使用不会记进 ${USAGE.record}（Story 命令照常记）；`
    + '恢复采集要把它改成 true 或删掉这个键（Framework 默认开启）'
  : null;

const PKG_MANIFEST_TEXT = read(pkgManifest);
const PKG_SKILLS = (() => {
  try {
    const pkg = parseYaml(PKG_MANIFEST_TEXT);
    const skills = pkg?.provides?.skills;
    if (pkg?.kind === 'plugin') {
      if (!skills || typeof skills !== 'object' || Array.isArray(skills)) {
        throw new Error('provides.skills 必须是 Skill ID 到包内 SKILL.md 的映射');
      }
      return Object.keys(skills);
    }
    return (skills ?? []).filter(s => typeof s === 'string');
  } catch (e) {
    return die(`包的 ${pkgManifest} 读不出（${e.message}）`, 2, 'package');
  }
})();
const PKG_VERSION = manifestValue(PKG_MANIFEST_TEXT, 'version');
const tgtManifest = join(TDIR, 'manifest.yaml');
const devopsManifest = join(TDIR, 'devops', 'manifest.yaml');
const IS_PLUGIN_20 = existsSync(devopsManifest) && (!existsSync(tgtManifest) || manifestValue(read(tgtManifest), 'kind') === 'host');
const OWNER_DIR = IS_PLUGIN_20 ? join(TDIR, 'devops') : TDIR;
const BIZ_MANIFEST = join(TDIR, ...BIZ_KNOWLEDGE_MANIFEST.split('/'));
const REVIEW_REL = IS_PLUGIN_20 ? 'devops/.adapt/knowledge-review.md' : '.adapt/knowledge-review.md';
const INSTALLED = IS_PLUGIN_20
  ? manifestValue(read(devopsManifest), 'version') ?? '0'
  : (existsSync(tgtManifest) ? manifestValue(read(tgtManifest), 'version') ?? '0' : null);
const legacyPresent = LEGACY_DIRS.some(d => existsSync(join(TDIR, d)));
const STATE = IS_PLUGIN_20 ? (legacyPresent ? 'legacy_upgrade' : 'upgrade') : (existsSync(tgtManifest) ? (legacyPresent ? 'legacy_upgrade' : 'upgrade') : 'fresh');
const TARGET_ADAPTATION = targetAdaptation(OWNER_DIR, TDIR, tgtManifest, IS_PLUGIN_20);
const CHANGE_ENTRIES = changeEntries();

function changeEntries() {
  const file = join(BASE_DIR, ...CHANGES.split('/'));
  if (!existsSync(file)) die(`包里没有升级演进记录：${CHANGES}`, 2, 'package');
  const out = [];
  let version = null;
  read(file).split(/\r?\n/).forEach((line, i) => {
    const head = line.match(/^##\s+(\d+(?:\.\d+)+)\s*$/);
    if (head) { version = head[1]; return; }
    if (version && /^\s+-\s/.test(line)) die(`${CHANGES} 第 ${i + 1} 行是缩进的子项：演进记录每条一行、不用子项`, 2, 'package');
    if (!version || !/^-\s+\S/.test(line)) return;
    const m = line.match(/^-\s+\[([^\]]+)\]\s*(.+)$/);
    if (!m || !BLOCKS.includes(m[1])) die(`${CHANGES} 第 ${i + 1} 行没有块标签（${BLOCKS.map(b => `[${b}]`).join(' / ')}）`, 2, 'package');
    out.push({ version, block: m[1], text: m[2].trim() });
  });
  return out;
}

const newer = (a, b) => {
  const x = String(a).split('.').map(Number);
  const y = String(b).split('.').map(Number);
  for (let i = 0; i < Math.max(x.length, y.length); i += 1) {
    if ((x[i] ?? 0) !== (y[i] ?? 0)) return (x[i] ?? 0) > (y[i] ?? 0);
  }
  return false;
};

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

async function knowledgeCheck() {
  try {
    const api = await import(pathToFileURL(join(BASE_DIR, 'hooks', 'shared', 'knowledge.mjs')).href);
    const parsedBiz = IS_PLUGIN_20 ? api.parseBizKnowledgeManifest(TARGET, TDIR, BIZ_MANIFEST) : null;
    const k = api.activeKnowledge(TARGET);
    const problems = api.selfCheck(TARGET, k);
    if (problems.length) return { status: 'FAIL', problems };
    const entries = parsedBiz
      ? parsedBiz.entries
      : api.knowledgeRegistrations(TARGET).map(r => ({ path: r.file, file: r.file, enabled: true }));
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

const REVIEW_DIMENSIONS = ['granularity', 'fact_use', 'duplication', 'coding_boundary'];
const REVIEW_VERDICTS = ['PASS', 'WARN', 'FAIL', 'UNKNOWN', 'SKIP'];

const sha256Buf = buf => createHash('sha256').update(buf).digest('hex');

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
    if (IS_PLUGIN_20 && persistedDigest && persistedDigest === digest) return { ...base, status: 'valid', source: 'persisted', local_present: false };
    const msg = persistedDigest ? `${REVIEW_REL} 不在且持久 reviewed_knowledge_digest（${persistedDigest}）与当前摘要（${digest}）不一致：需独立重审` : `${REVIEW_REL} 不在：还没有独立审查报告`;
    return { ...base, status: 'missing', source: 'none', local_present: false, problems: [msg] };
  }
  const st = lstatSync(file);
  if (st.isSymbolicLink() || !st.isFile()) return { ...base, status: 'invalid', source: 'local', local_present: true, local_status: 'invalid', problems: [`${REVIEW_REL} 不是普通文件（拒绝符号链接或目录）`] };
  const res = await validateReviewContent(read(file), digest, files);
  if (res.status === 'stale' && IS_PLUGIN_20 && persistedDigest && persistedDigest === digest) {
    return { ...base, status: 'valid', source: 'persisted', local_present: true, local_status: 'stale_old_object', local_digest: res.reportDigest, note: `本机 ${REVIEW_REL} 属于旧摘要（${res.reportDigest}），当前知识已由持久 reviewed_knowledge_digest 证明` };
  }
  return { ...base, ...res, source: 'local', local_present: true, local_status: res.status, sha256: sha256Buf(readFileSync(file)) };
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

function appendGitignoreLines(root, linesToAdd) {
  if (!linesToAdd.length) return [];
  const f = join(root, '.gitignore');
  const body = `${linesToAdd.join('\n')}\n`;
  let fd = null;
  try {
    fd = openSync(f, 'wx');
    writeSync(fd, body, 'utf8');
    fsyncSync(fd);
    return linesToAdd;
  } catch (e) {
    if (e?.code !== 'EEXIST') throw e;
  } finally {
    if (fd !== null) { try { closeSync(fd); } catch {} fd = null; }
  }
  fd = openSync(f, 'a');
  try {
    writeSync(fd, `\n${body}`, 'utf8');
    fsyncSync(fd);
  } finally {
    closeSync(fd);
  }
  return linesToAdd;
}

const KNOWLEDGE_FORMS = { facts: ['facets', 'halves'], constraints: ['entries'], patterns: ['halves'] };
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

function syncBizKnowledgeManifest(dryRun = false) {
  const bizRoot = join(TDIR, 'devops', 'knowledge');
  const bizManifest = join(bizRoot, 'manifest.yaml');
  const legacyRoot = join(TDIR, KNOWLEDGE);
  const legacy = scanKnowledgeDocs(legacyRoot);
  const existing = scanKnowledgeDocs(bizRoot);
  const conflicts = [...legacy.bad.map(b => `旧知识格式损坏：knowledge/${b}`)];
  if (conflicts.length) return { created: false, written: [], reused: [], pending: [], conflicts };

  const publishTargets = (list) => {
    const written = [], reused = [];
    for (const p of list) {
      const dst = join(bizRoot, ...p.split('/'));
      const reuseExisting = () => {
        const c = classifyKnowledgeDoc(dst, existsSync(bizRoot) ? realpathSync(bizRoot) : null);
        if (c.state !== 'valid') { conflicts.push(`devops/knowledge/${p} 已有目标件无效或非普通文件（${c.reason ?? c.state}）：保留原件`); return false; }
        reused.push(`devops/knowledge/${p}`);
        return true;
      };
      if (existsSync(dst)) { if (!reuseExisting()) return { written, reused, ok: false }; continue; }
      const pub = publishExclusive(dst, readFileSync(join(legacyRoot, ...p.split('/'))));
      if (pub.ok) written.push(`devops/knowledge/${p}`);
      else if (pub.reason === 'target_exists') { if (!reuseExisting()) return { written, reused, ok: false }; }
      else { conflicts.push(`devops/knowledge/${p} 原子发布失败（${pub.reason}）：保留原件`); return { written, reused, ok: false }; }
    }
    return { written, reused, ok: true };
  };

  const handleExisting = () => {
    let entries;
    try { entries = parseBizKnowledgeManifest(TARGET, TDIR, bizManifest).entries; } catch (e) {
      return { created: false, written: [], reused: [], pending: [], conflicts: [e.message] };
    }
    const known = new Set(entries.map(e => e.path.toLowerCase()));
    const missing = legacy.valid.filter(p => !known.has(p.toLowerCase())).sort();
    if (!missing.length || dryRun) return { created: false, written: [], reused: [], pending: dryRun ? missing : [], conflicts: [] };
    const pub = publishTargets(missing);
    if (!pub.ok) return { created: false, written: pub.written, reused: pub.reused, pending: [], conflicts };
    let fresh;
    try { fresh = parseBizKnowledgeManifest(TARGET, TDIR, bizManifest).entries; } catch (e) {
      return { created: false, written: pub.written, reused: pub.reused, pending: [], conflicts: [e.message] };
    }
    const freshKnown = new Set(fresh.map(e => e.path.toLowerCase()));
    const stillMissing = missing.filter(p => !freshKnown.has(p.toLowerCase()));
    return { created: false, written: pub.written, reused: pub.reused, pending: stillMissing, conflicts: [] };
  };

  if (existsSync(bizManifest)) return handleExisting();
  const ordered = [...new Set([...existing.valid, ...legacy.valid])].sort();
  if (dryRun) return { created: false, written: [], reused: [], pending: [], conflicts: [] };
  const pubFiles = publishTargets(legacy.valid);
  if (!pubFiles.ok) return { created: false, written: pubFiles.written, reused: pubFiles.reused, pending: [], conflicts };
  const text = ordered.length ? `entries:\n${ordered.map(p => `  - {path: ${yamlStr(p)}, enabled: true}`).join('\n')}\n` : 'entries: []\n';
  const pub = publishExclusive(bizManifest, Buffer.from(text, 'utf8'));
  if (pub.reason === 'target_exists') return handleExisting();
  if (!pub.ok) { conflicts.push(`devops/knowledge/manifest.yaml 原子发布失败（${pub.reason}）：保留原件`); return { created: false, written: pubFiles.written, reused: pubFiles.reused, pending: [], conflicts }; }
  return { created: true, written: [...pubFiles.written, 'devops/knowledge/manifest.yaml'], reused: pubFiles.reused, pending: [], conflicts: [] };
}

function pendingKnowledgeState() {
  if (!IS_PLUGIN_20) return { pending: [], conflicts: [] };
  const { pending, conflicts } = syncBizKnowledgeManifest(true);
  return { pending, conflicts };
}

async function followUp() {
  const since = TARGET_ADAPTATION.doc.adapted_for ?? '0';
  const items = Object.fromEntries(BLOCKS.map(b => [b, []]));
  for (const e of CHANGE_ENTRIES) {
    if (newer(e.version, since) && items[e.block]) items[e.block].push(`${e.version}：${e.text}`);
  }
  return { since, installed: INSTALLED, items, adapters: adaptersStatus(), check: await knowledgeCheck() };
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

function pluginEntryProblems() {
  let native;
  try { native = loadNative(TARGET); } catch (e) { return [`宿主入口核不了（${e.message}）`]; }
  const { inspectInstanceExtensions } = native.module('scripts/utils/extension-inspect.ts');
  const insp = inspectInstanceExtensions(TARGET, native.frameworkRoot, { ability: 'devops' });
  const errs = (insp.manifestErrors ?? []).map(e => e.message ?? String(e));
  const bridges = (insp.findings ?? [])
    .filter(f => f.code?.startsWith('extension_bridge_') && f.code !== 'extension_bridge_adapter_unsupported')
    .map(f => `${f.message}${f.suggestion ? `（${f.suggestion}）` : ''}`);
  const hasBridge = (insp.rows ?? []).some(r => r.type === 'bridge' && r.ability === 'devops');
  if (!errs.length && !bridges.length && !hasBridge) {
    return ['未检测到已物化的 devops 宿主入口桥（请确认 materialized_adapters 并执行 extension.ts materialize）'];
  }
  return [...errs, ...bridges];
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
    if (!readFileSync(gi).equals(Buffer.from('*\n'))) {
      die(`${extDir(TARGET)}/devops/.adapt/.gitignore 内容非预期（期望仅一行 * 加 LF 行尾）：已保留原件，请确认清理或修正后重试`, 1);
    }
    return false;
  }
  const fd = openSync(gi, 'wx');
  try { writeSync(fd, '*\n', 'utf8'); } finally { closeSync(fd); }
  return true;
}

const MANIFEST_LOCK = join(TDIR, 'devops', '.adapt', '.knowledge-manifest.lock');
function failOnManifestLock(lockFile = MANIFEST_LOCK) {
  let info = '', rec = '';
  try {
    const raw = read(lockFile).trim(), meta = raw.startsWith('{') ? JSON.parse(raw) : { pid: Number(raw) };
    const pid = Number(meta?.pid);
    let alive = null;
    if (Number.isInteger(pid) && pid > 0) { try { process.kill(pid, 0); alive = true; } catch (pe) { alive = pe?.code === 'EPERM'; } }
    info = `（pid=${pid || '未知'}${meta?.startedAt ? `，开始=${meta.startedAt}` : ''}${alive === false ? '，进程已退出，疑似强杀残锁' : alive === true ? '，进程仍在运行' : ''}）`;
    if (meta?.origBackup && !existsSync(BIZ_MANIFEST) && existsSync(join(TDIR, ...String(meta.origBackup).split('/')))) {
      rec = `；检测到 ${BIZ_KNOWLEDGE_MANIFEST} 缺失而原像备份 ${meta.origBackup} 仍在，请先核对并将该原像移回 ${BIZ_KNOWLEDGE_MANIFEST}`;
    }
  } catch {}
  die(`检测到适配写锁 ${rel(TDIR, lockFile)}${info}：已停止写入${rec}。确认无编辑器或其他适配进程运行后，删除该锁文件再重跑 --mark-adapted`, 1);
}

function writeBizManifestCursor(expectedDigest, preManifestBuf, preReviewBuf) {
  const reviewFile = join(TDIR, ...REVIEW_REL.split('/'));
  const preSha = sha256Buf(preManifestBuf), preRevSha = sha256Buf(preReviewBuf);
  const mDir = dirname(BIZ_MANIFEST), mBase = basename(BIZ_MANIFEST);
  const swapHit = [`.${mBase}.swp`, `.${mBase}.swo`, `.#${mBase}`].find(n => existsSync(join(mDir, n)));
  if (swapHit) die(`检测到编辑器锁/交换文件 ${swapHit}：已停止写入 ${BIZ_KNOWLEDGE_MANIFEST}，请先保存并关闭编辑器后重跑 --mark-adapted`, 1);
  ensureAdaptDir();
  const lockFile = MANIFEST_LOCK;
  const tag = `${process.pid}.${Date.now()}`;
  const origPath = join(mDir, `.${mBase}.orig.${tag}`);
  let lockFd = null, tmpPath = null, movedPath = null;
  const cleanup = () => {
    if (movedPath && existsSync(movedPath)) {
      if (!existsSync(BIZ_MANIFEST)) { try { linkSync(movedPath, BIZ_MANIFEST); } catch {} }
      if (existsSync(BIZ_MANIFEST)) { try { rmSync(movedPath, { force: true }); } catch {} }
      movedPath = null;
    }
    if (tmpPath) { try { if (existsSync(tmpPath)) rmSync(tmpPath, { force: true }); } catch {} tmpPath = null; }
    if (lockFd !== null) { try { closeSync(lockFd); } catch {} lockFd = null; }
    try { if (existsSync(lockFile)) rmSync(lockFile, { force: true }); } catch {}
  };
  try {
    lockFd = openSync(lockFile, 'wx');
    writeSync(lockFd, `${JSON.stringify({ pid: process.pid, startedAt: new Date().toISOString(), target: BIZ_KNOWLEDGE_MANIFEST, origBackup: rel(TDIR, origPath) })}\n`, 'utf8');
  } catch (e) {
    if (e?.code === 'EEXIST') failOnManifestLock(lockFile);
    throw e;
  }
  process.once('exit', cleanup);
  try {
    const nowBuf = ordinaryFileBuf(BIZ_MANIFEST, BIZ_KNOWLEDGE_MANIFEST);
    const revBuf = ordinaryFileBuf(reviewFile, REVIEW_REL);
    if (sha256Buf(nowBuf) !== preSha) die(`写前复核发现 ${BIZ_KNOWLEDGE_MANIFEST} 已被修改：已停止写入，请先保存并关闭编辑器，再重新进入适配`, 1);
    if (sha256Buf(revBuf) !== preRevSha) die(`写前复核发现本机独审报告 ${REVIEW_REL} 已变更：已停止写入，请重跑 --status / --mark-adapted`, 1);
    const fresh = parseBizKnowledgeManifest(TARGET, TDIR, BIZ_MANIFEST);
    if (knowledgeDigest(fresh.entries) !== expectedDigest) die('写前复核发现知识正文或登记摘要已变化：已停止写入，请重新核对并独审', 1);
    const fp = pendingKnowledgeState();
    if (fp.conflicts.length || fp.pending.length) die('写前复核发现新的待登记旧知识或清单冲突：已停止写入', 1);
    if (fresh.adapted_for === PKG_VERSION && fresh.reviewed_knowledge_digest === expectedDigest) return { changed: false };
    const nextBuf = Buffer.from(patchBizManifestFields(nowBuf.toString('utf8'), { adapted_for: PKG_VERSION, reviewed_knowledge_digest: expectedDigest }), 'utf8');
    const nextSha = sha256Buf(nextBuf);
    tmpPath = join(mDir, `.${mBase}.tmp.${tag}`);
    let tfd = null;
    try {
      tfd = openSync(tmpPath, 'wx');
      writeSync(tfd, nextBuf, 0, nextBuf.length, 0);
      fsyncSync(tfd);
    } finally { if (tfd !== null) closeSync(tfd); }
    const probePath = join(mDir, `.${mBase}.probe.${tag}`);
    try { linkSync(tmpPath, probePath); rmSync(probePath, { force: true }); } catch (e) {
      try { if (existsSync(probePath)) rmSync(probePath, { force: true }); } catch {}
      die(`当前文件系统无法建立原子硬链保护（${e.code ?? e.message}）：已保留 ${BIZ_KNOWLEDGE_MANIFEST} 原件并停止写入`, 1);
    }
    if (sha256Buf(ordinaryFileBuf(BIZ_MANIFEST, BIZ_KNOWLEDGE_MANIFEST)) !== preSha) {
      die(`提交前复核发现 ${BIZ_KNOWLEDGE_MANIFEST} 已被并发修改：已停止写入并保留原件，请先保存关闭编辑器后重跑`, 1);
    }
    renameSync(BIZ_MANIFEST, origPath);
    movedPath = origPath;
    if (sha256Buf(readFileSync(movedPath)) !== preSha) {
      try { linkSync(movedPath, BIZ_MANIFEST); } catch (le) { if (le?.code !== 'EEXIST') throw le; }
      rmSync(movedPath, { force: true }); movedPath = null;
      die(`提交瞬间检测到外部并发保存 ${BIZ_KNOWLEDGE_MANIFEST}：已还原最新人工修改且未写入游标，请先保存关闭编辑器后重跑`, 1);
    }
    try {
      linkSync(tmpPath, BIZ_MANIFEST);
    } catch (e) {
      if (e?.code === 'EEXIST') {
        rmSync(movedPath, { force: true }); movedPath = null;
        die(`提交瞬间检测到外部原子替换保存 ${BIZ_KNOWLEDGE_MANIFEST}：已保留最新人工修改且未写入游标，请先保存关闭编辑器后重跑`, 1);
      }
      try { linkSync(movedPath, BIZ_MANIFEST); } catch {}
      throw e;
    }
    if (sha256Buf(readFileSync(movedPath)) !== preSha) {
      if (existsSync(BIZ_MANIFEST) && sha256Buf(readFileSync(BIZ_MANIFEST)) === nextSha) renameSync(movedPath, BIZ_MANIFEST);
      else rmSync(movedPath, { force: true });
      movedPath = null;
      die(`提交瞬间检测到外部原位并发保存 ${BIZ_KNOWLEDGE_MANIFEST}：已还原最新人工修改且未写入游标，请先保存关闭编辑器后重跑`, 1);
    }
    rmSync(movedPath, { force: true }); movedPath = null;
    rmSync(tmpPath, { force: true }); tmpPath = null;
    if (sha256Buf(ordinaryFileBuf(BIZ_MANIFEST, BIZ_KNOWLEDGE_MANIFEST)) !== nextSha) {
      die(`提交后复核发现 ${BIZ_KNOWLEDGE_MANIFEST} 已被外部并发保存：已保留最新人工修改且未确认游标，请保存关闭编辑器后重跑 --status / --mark-adapted`, 1);
    }
    const rb = parseBizKnowledgeManifest(TARGET, TDIR, BIZ_MANIFEST);
    if (rb.adapted_for !== PKG_VERSION || rb.reviewed_knowledge_digest !== expectedDigest || knowledgeDigest(rb.entries) !== expectedDigest) die(`写回读回校验失败：${BIZ_KNOWLEDGE_MANIFEST} 内容与预期不一致`, 1);
    return { changed: true };
  } finally {
    process.off('exit', cleanup);
    cleanup();
  }
}

function writeAdaptedFor() {
  const file = join(OWNER_DIR, ADAPTATION);
  mkdirSync(dirname(file), { recursive: true });
  const lines = (existsSync(file) ? read(file) : '').split(/\r?\n/).filter(l => l.trim() && l.trim() !== '{}');
  const row = `adapted_for: ${JSON.stringify(PKG_VERSION)}`;
  const at = lines.findIndex(l => /^adapted_for\s*:/.test(l));
  if (at >= 0) lines[at] = row;
  else lines.push(row);
  const next = `${lines.join('\n')}\n`;
  if (!existsSync(file) || read(file) !== next) writeFileSync(file, next, 'utf8');
}

function reviewGap(f) {
  if (f.check.status !== 'PASS' || f.check.review?.status === 'valid') return null;
  const r = f.check.review ?? { status: 'missing', problems: ['缺少独立审查结果'] };
  return `知识独审未通过（${r.status}）：${(r.problems ?? []).join('；')}——先用 --status 获取当前摘要 ${f.check.digest ?? ''}，按 reference/knowledge-review.md 交独立审查`;
}

async function printFollowUp() {
  const f = await followUp();
  const kMig = pendingKnowledgeState();
  const adGap = adapterGap(f.adapters), rGap = reviewGap(f), kItems = f.items.知识 ?? [], kFiles = f.check.files ?? [];
  const regBiz = IS_PLUGIN_20 ? kFiles : (existsSync(tgtManifest) ? (parseYaml(read(tgtManifest))?.provides?.knowledge ?? []) : [])
    .filter(x => { const p = typeof x === 'string' ? x.trim() : String(x?.path ?? '').trim(); return p && p !== KNOWLEDGE_SKILL_ENTRY && p !== 'skills/story-knowledge/SKILL.md'; });
  const persistedDone = !IS_PLUGIN_20 || (TARGET_ADAPTATION.doc.adapted_for === PKG_VERSION
    && TARGET_ADAPTATION.doc.reviewed_knowledge_digest === f.check.digest);
  const kReady = f.check.status === 'PASS' && !kItems.length && !rGap && !kMig.pending.length && !kMig.conflicts.length
    && (IS_PLUGIN_20 ? persistedDone : Boolean(kFiles.length));
  const kState = kReady ? '知识可用' : (regBiz.length && f.check.status !== 'PASS' ? '知识加载失败' : '知识待写');
  console.log(`[adapt-scan] 状态：机制已安装（${PKG_VERSION}） / ${kState}（登记 ${regBiz.length} 份，可读 ${kFiles.length} 份，校验 ${f.check.status}） / 对接 ${f.adapters.status}`);
  if (Object.values(f.items).some(list => list.length) || f.check.status !== 'PASS' || adGap || rGap || kMig.pending.length || kMig.conflicts.length || (IS_PLUGIN_20 && !persistedDone)) {
    if (f.check.status !== 'PASS') console.log(`[adapt-scan] 知识加载失败：${f.check.problems.join('；')}`);
    if (kMig.conflicts.length) console.log(`[adapt-scan] 待迁旧知识或清单异常：${kMig.conflicts.join('；')}`);
    if (kMig.pending.length) console.log(`[adapt-scan] 仍有 ${kMig.pending.length} 项合法旧知识未登记（${kMig.pending.join('、')}）：先在 devops/knowledge/manifest.yaml 登记或显式停用，再完成适配`);
    if (rGap) console.log(`[adapt-scan] ${rGap}`);
    if (adGap) console.log(`[adapt-scan] 尚欠对接层：${adGap}`);
    const branch = f.since === '0'
      ? (!regBiz.length
        ? '首次安装且正式知识为空：先从仓内一个常规业务操作起手，走 knowledge-adaptation.md「首次安装作者」与 knowledge-topics.md 取证起草（下方演进条目作查漏清单）'
        : f.check.status === 'PASS'
          ? '无游标但已有正式知识可读：走 knowledge-adaptation.md「无游标已有知识」，从基线核覆盖并保留有效原文与编号，不自行推测游标'
          : '无游标且已有知识登记但加载失败：先按上面错误修好已有知识或登记并保住现稿，不派首次重写')
      : (!kItems.length && (rGap || (IS_PLUGIN_20 && !persistedDone))
        ? `已有知识缺少有效独审报告或持久摘要未落盘：保留游标 ${f.since}，先用 --status 获取当前摘要并按 reference/knowledge-review.md 交独立审查后执行 --mark-adapted`
        : `已适配 ${f.since}，只看晚于游标的变更：走 knowledge-adaptation.md「已有知识的升级作者」定向修订`);
    console.log(`[adapt-scan] 下一步（条目是待判断的适配主题，不表示目标仓已采用）：${branch}；按块摆出来，停一次问人「现在做这些适配吗」；`
      + '选稍后就不写任何东西；选中的知识（含独审）与对接适配交回后跑 --mark-adapted 记 adapted_for 与 reviewed_knowledge_digest');
  } else {
    if (!IS_PLUGIN_20) writeAdaptedFor();
    console.log(`[adapt-scan] 目标已按包的版本适配，入口、知识与对接（${f.adapters.status}）已核，adapted_for 已为 ${PKG_VERSION}`);
  }
  console.log(`[adapt-scan] 按版本跟进：${JSON.stringify(f)}`);
  return true;
}

if (mode === '--status') {
  const manifestSrc = IS_PLUGIN_20 ? devopsManifest : tgtManifest;
  const ident = key => (existsSync(manifestSrc) ? manifestValue(read(manifestSrc), key) : null);
  const out = {
    mode: 'status', package: { version: PKG_VERSION },
    target: {
      installed: IS_PLUGIN_20 || existsSync(tgtManifest), state: STATE, version: INSTALLED,
      name: ident('name'), description: ident('description'),
      adapters: adaptersStatus(), adapted_for: TARGET_ADAPTATION.doc.adapted_for ?? null,
      ...(IS_PLUGIN_20 ? { reviewed_knowledge_digest: TARGET_ADAPTATION.doc.reviewed_knowledge_digest ?? null } : {}),
    },
    history: 'unknown：升级前所装版本与历次已完成的适配读不到，以上次交回为准；items 只按当前游标推导',
  };
  if (!IS_PLUGIN_20 && !existsSync(tgtManifest)) {
    console.log(JSON.stringify({ ...out, state: 'not_installed' }, null, 2));
    process.exit(0);
  }
  const f = await followUp();
  out.items = f.items;
  out.knowledge = f.check;
  const kMig = pendingKnowledgeState();
  if (kMig.pending.length) {
    out.pending_knowledge_registration = kMig.pending;
    out.adaptation_complete = false;
    out.pending_reason = '存在未登记的合法旧知识，需在 devops/knowledge/manifest.yaml 登记（启用后重审）或显式停用后再完成适配';
  }
  if (kMig.conflicts.length) {
    out.knowledge_migration_conflicts = kMig.conflicts;
    out.adaptation_complete = false;
  }
  if (IS_PLUGIN_20 && out.adaptation_complete !== false) {
    out.adaptation_complete = Boolean(f.check.status === 'PASS' && f.check.review?.status === 'valid' && !adapterGap(f.adapters)
      && !Object.values(f.items).some(l => l.length) && TARGET_ADAPTATION.doc.adapted_for === PKG_VERSION
      && TARGET_ADAPTATION.doc.reviewed_knowledge_digest === f.check.digest);
  }
  console.log(JSON.stringify(out, null, 2));
  process.exit(f.check.status === 'PASS' ? 0 : 1);
}

if (mode === '--mark-adapted') {
  if (!IS_PLUGIN_20 && !existsSync(tgtManifest)) die('目标没有 manifest.yaml：还没装过，先 --apply');
  if (INSTALLED !== PKG_VERSION) {
    die(`目标机制是 ${INSTALLED}、包是 ${PKG_VERSION}：先 --apply 把机制升到包的版本，再做适配`);
  }
  let preManifestBuf = null, preReviewBuf = null;
  if (IS_PLUGIN_20) {
    if (existsSync(MANIFEST_LOCK)) failOnManifestLock();
    const entryProblems = pluginEntryProblems();
    if (entryProblems.length) die(`宿主入口核对不符，adapted_for 不写：\n  ${entryProblems.join('\n  ')}`, 2);
    preManifestBuf = ordinaryFileBuf(BIZ_MANIFEST, BIZ_KNOWLEDGE_MANIFEST, `目标没有 ${BIZ_KNOWLEDGE_MANIFEST}：先 --apply 建立业务知识清单`, 2);
    preReviewBuf = ordinaryFileBuf(join(TDIR, ...REVIEW_REL.split('/')), REVIEW_REL, `${REVIEW_REL} 不存在：--mark-adapted 每次必须核验当次本机独立审查报告，持久摘要不能替代本机报告`, 2);
  } else {
    let entries;
    try { entries = entryCheck(TARGET, PKG_SKILLS); } catch (e) { die(`宿主入口核不了（${e.message}）`, 2); }
    if (entries.problems.length) die(`宿主入口核对不符，adapted_for 不写：\n  ${entries.problems.join('\n  ')}`, 2);
  }
  const f = await followUp();
  if (f.check.status !== 'PASS') die(`知识不能按当前协议加载，适配还没做完：\n  ${f.check.problems.join('\n  ')}`, 2);
  const kMig = pendingKnowledgeState();
  if (kMig.conflicts.length) die(`业务知识清单或待迁旧知识存在异常，adapted_for 不写：\n  ${kMig.conflicts.join('\n  ')}`, 2);
  if (kMig.pending.length) {
    die(`仍有 ${kMig.pending.length} 项合法旧知识未在 ${extDir(TARGET)}/devops/knowledge/manifest.yaml 登记（${kMig.pending.join('、')}）：`
      + '先完成登记（启用后重审）或显式停用，再跑 --mark-adapted，adapted_for 不写', 2);
  }
  if (IS_PLUGIN_20 && (f.check.review?.source !== 'local' || f.check.review?.status !== 'valid')) {
    const why = f.check.review?.local_status === 'stale_old_object'
      ? `本机 ${REVIEW_REL} 属于旧摘要（${f.check.review.local_digest}），不匹配当前摘要 ${f.check.digest}`
      : (reviewGap(f) ?? `本机 ${REVIEW_REL} 未通过当前摘要校验`);
    die(`${why}\n  --mark-adapted 必须核验当次本机普通审查报告，持久摘要不能替代，adapted_for 不写`, 2);
  }
  const rGap = reviewGap(f);
  if (rGap) die(`${rGap}\n  机制已经装好，知识适配未完成，adapted_for 不写`, 2);
  const adGap = adapterGap(f.adapters);
  if (adGap) die(`${adGap}；适配未完成，adapted_for 不写`, 2);
  if (IS_PLUGIN_20) {
    const w = writeBizManifestCursor(f.check.digest, preManifestBuf, preReviewBuf);
    console.log(`[adapt-scan] 目标知识读回与本机独审通过，对接状态 ${f.adapters.status}（${f.adapters.dir}），${w.changed ? '已写入' : '已一致零写入'} ${BIZ_KNOWLEDGE_MANIFEST}（adapted_for=${PKG_VERSION}，reviewed_knowledge_digest=${f.check.digest}）`);
  } else {
    writeAdaptedFor();
    console.log(`[adapt-scan] 宿主入口与目标知识读回通过，对接状态 ${f.adapters.status}（${f.adapters.dir}），adapted_for 记为 ${PKG_VERSION}`);
  }
  process.exit(0);
}

if (mode === '--apply' || mode === '--prepare-init') {
  const prep = mode === '--prepare-init', dryRun = argv.includes('--dry-run');
  if (!repoInfo(TARGET).ok) {
    die(`目标不在 git 仓库内：${TARGET}\n  这一次要改写或清理旧机制与宿主入口，没存档的改动被盖掉就找不回来了。`);
  }
  if (IS_PLUGIN_20 && !prep) {
    if (existsSync(MANIFEST_LOCK)) failOnManifestLock();
    const kSync = syncBizKnowledgeManifest(dryRun);
    if (kSync.conflicts.length) die(`停：业务知识清单或待迁文件存在异常：\n  ${kSync.conflicts.join('\n  ')}\n  清单、旧源与目标原件均已保留，游标未改`, 2);
    if (kSync.pending.length) {
      const mRel = `${extDir(TARGET)}/devops/knowledge/manifest.yaml`;
      console.error(`[adapt-scan] 现有业务知识清单 ${mRel} 保持原字节未覆盖，待知识维护者登记 ${kSync.pending.length} 项：`);
      if (kSync.written.length) console.error(`  已独占发布目标正文：${kSync.written.join('、')}`);
      if (kSync.reused.length) console.error(`  已保留现有目标正文：${kSync.reused.join('、')}`);
      console.error('  请在编辑器打开当前清单，保留你的最新顺序与启停决定后按需追加以下条目，再重跑同一 --apply：');
      kSync.pending.forEach(p => console.error(`    - {path: ${yamlStr(p)}, enabled: true}`));
      process.exit(1);
    }
    if (dryRun) { console.log('[adapt-scan] 写前预检通过（dry-run，目标零字节写入）'); process.exit(0); }
    const written = [...kSync.written];
    const missing = missingGitignoreLines(TARGET);
    if (usageBlockedBy(TARGET).startsWith('.gitignore:')) missing.push(`!/${USAGE.record}`);
    if (appendGitignoreLines(TARGET, missing).length) written.push('.gitignore');
    const preFollow = await followUp();
    const alreadyDone = Boolean(preFollow.check.status === 'PASS' && preFollow.check.review?.status === 'valid'
      && !adapterGap(preFollow.adapters) && !Object.values(preFollow.items).some(l => l.length)
      && TARGET_ADAPTATION.doc.adapted_for === PKG_VERSION
      && TARGET_ADAPTATION.doc.reviewed_knowledge_digest === preFollow.check.digest);
    if ((!alreadyDone || existsSync(join(TDIR, 'devops', '.adapt'))) && ensureAdaptDir()) {
      written.push('devops/.adapt/.gitignore');
    }
    const usage = await ensureUsage();
    console.log(written.length ? `[adapt-scan] 2.0 业务适配完成：写入 ${written.length} 个文件（${written.join('、')}）` : '[adapt-scan] 2.0 业务适配无变更（幂等重入，零写入）');
    usage.lines.forEach(l => console.log(l));
    if (HOOKS_OFF) console.log(HOOKS_OFF);
    const followOk = await printFollowUp();
    process.exit(usage.ok && followOk ? 0 : 1);
  }
  const currentManifest = existsSync(tgtManifest) ? read(tgtManifest) : '';
  const tgtDoc = currentManifest ? (parseYaml(currentManifest) ?? {}) : {};
  const owned = storyOwnedSet(tgtDoc);
  const composedText = composeManifest(PKG_MANIFEST_TEXT, currentManifest, freshIdentity(TARGET));
  const bizRefs = manifestRefs(parseYaml(composedText) ?? {});
  const composedName = manifestValue(composedText, 'name');
  if (!SLUG.test(composedName ?? '')) {
    die(`目标 manifest 的 name（${composedName}）不是小写 slug：Framework 按它识别扩展，`
      + '先把它改成小写字母开头、只含小写字母数字与 _ -，再升级。目标一个字节未写', 2);
  }
  let candidate;
  try {
    candidate = candidateProblems(TARGET, (dir) => {
      for (const p of walk(BASE_DIR)) {
        mkdirSync(dirname(join(dir, 'base', ...p.split('/'))), { recursive: true });
        copyFileSync(join(BASE_DIR, ...p.split('/')), join(dir, 'base', ...p.split('/')));
      }
      writeFileSync(join(dir, 'manifest.yaml'), composedText, 'utf8');
      const skip = new Set(['base', 'manifest.yaml', ADAPTATION]);
      for (const p of walk(TDIR, TDIR, skip)) {
        if (owned.has(p) || p.startsWith(`${LEGACY_ADAPTERS}/`)) continue;
        mkdirSync(dirname(join(dir, ...p.split('/'))), { recursive: true });
        copyFileSync(join(TDIR, ...p.split('/')), join(dir, ...p.split('/')));
      }
    });
  } catch (e) {
    die(`待装的扩展核不了（${e.message}）`);
  }
  if (candidate.length) {
    console.error(`[adapt-scan] 停：待装的扩展有 ${candidate.length} 处 Framework 不认的登记：`);
    candidate.forEach(c => console.error(`  ${c}`));
    die('包或目标的知识登记要先修好。目标一个字节未写', 2);
  }
  let plan;
  try { plan = entryPlan(TARGET, PKG_SKILLS, { includeEntries: !prep }); } catch (e) { die(`宿主入口核不了（${e.message}）`); }

  const extRel = extDir(TARGET);
  const { retireOwn: legacyOwn, modifiedOwn, unknownLegacy } = legacyState(tgtDoc, bizRefs);
  const legacyFiles = prep ? [] : legacyOwn.map(p => `${extRel}/${p}`);
  const adapterPlan = prep ? { copy: [], removeFlat: [], conflicts: [] } : planAdapterMigration();
  const writeSurface = new Set(prep ? [...plan.retire] : [...legacyFiles, ...adapterPlan.removeFlat.map(p => `${extRel}/${p}`), ...plan.pendingEntries, ...plan.retire, ...plan.pendingBridges]);
  if (existsSync(tgtManifest) && lf(currentManifest) !== lf(composedText)) writeSurface.add(`${extRel}/manifest.yaml`);
  if (TARGET_ADAPTATION.text !== null && existsSync(join(TDIR, ADAPTATION))) writeSurface.add(`${extRel}/${ADAPTATION}`);
  if (!prep && (missingGitignoreLines(TARGET).length || usageBlockedBy(TARGET).startsWith('.gitignore:'))) writeSurface.add('.gitignore');
  if (STATE === 'fresh' && !config(TARGET)?.paths?.extension_dir) writeSurface.add('framework.config.json');

  const dirty = dirtyPaths(TARGET).filter(p => writeSurface.has(p));
  if (dirty.length) {
    console.error(`[adapt-scan] 停：写入面上有 ${dirty.length} 处未提交改动，升级会盖掉它们：`);
    dirty.forEach(p => console.error(`  ${p}`));
    die('先提交或暂存自己的改动再升级——本命令不替你动工作区（不 stash、不提交）', 2);
  }
  if (opt('--source-base')) checkBaseReplace(extRel);
  const keyConflicts = manifestConflicts(parseYaml(PKG_MANIFEST_TEXT) ?? {}, tgtDoc, owned);
  if (keyConflicts.length) die(`停：根 manifest 有 ${keyConflicts.length} 处同键异主冲突，保留目标原件：\n  ${keyConflicts.join('\n  ')}\n  请调整业务键或路径后再升级。目标一个字节未写`, 2);
  if (modifiedOwn.length) {
    console.error(`[adapt-scan] 停：旧包同名路径下发现 ${modifiedOwn.length} 处非受支持旧版原件（疑似已改为业务代码），保留文件与登记：`);
    modifiedOwn.forEach(p => console.error(`  ${extRel}/${p}`));
    die('请先将业务修改挪到自有路径并更新 manifest.yaml，或确认可弃后删除再升级。目标一个字节未写', 2);
  }
  if (unknownLegacy.length) {
    console.error(`[adapt-scan] 停：旧机制目录下发现 ${unknownLegacy.length} 处未归属且未在 manifest 登记的文件，保留不动：`);
    unknownLegacy.forEach(p => console.error(`  ${extRel}/${p}`));
    die('请确认去留（归属业务则登记或移至自有目录，无用则删除）再升级。目标一个字节未写', 2);
  }
  if (adapterPlan.conflicts.length) {
    console.error(`[adapt-scan] 停：对接层迁移存在 ${adapterPlan.conflicts.length} 处冲突或未决依赖：`);
    adapterPlan.conflicts.forEach(c => console.error(`  ${c}`));
    die('先解决冲突或由对接拥有者将完整脚本组移入 adapters/scripts/ 后再升级。目标一个字节未写', 2);
  }
  if (!prep && existsSync(join(TARGET, ...USAGE.record.split('/')))) {
    const u = await usageWriter(BASE_DIR, 'inspect');
    if (!u.ok) die(`使用记录 ${USAGE.record} 不合法（${(u.errors ?? []).join('；')}）：它不会被当成空表覆盖。机制一个字节没写，修好后重跑 --apply`, 2);
  }
  if (plan.conflicts.length) {
    console.error(`[adapt-scan] 停：宿主入口有 ${plan.conflicts.length} 处 Framework 物化会覆盖或不接管的内容：`);
    plan.conflicts.forEach(c => console.error(`  ${c}`));
    die('这些内容要保留就挪到它自己的位置，确认可弃就删掉，再升级。目标一个字节未写', 2);
  }
  if (dryRun) {
    console.log('[adapt-scan] 写前预检通过（dry-run，目标零字节写入）');
    process.exit(0);
  }
  const written = [];
  const removed = [];
  if (!existsSync(tgtManifest) || lf(read(tgtManifest)) !== lf(composedText)) {
    mkdirSync(dirname(tgtManifest), { recursive: true });
    writeFileSync(tgtManifest, composedText, 'utf8');
    written.push('manifest.yaml');
  }
  if (TARGET_ADAPTATION.text !== null) {
    writeFileSync(join(TDIR, ADAPTATION), TARGET_ADAPTATION.text, 'utf8');
    written.push(ADAPTATION);
  }
  if (STATE === 'fresh') {
    const cfgFile = join(TARGET, 'framework.config.json');
    const cfg = config(TARGET);
    if (!cfg?.paths?.extension_dir) {
      cfg.paths = { ...(cfg.paths || {}), extension_dir: 'doc/extensions' };
      writeFileSync(cfgFile, `${JSON.stringify(cfg, null, 2)}\n`, 'utf8');
      written.push('framework.config.json');
    }
  }
  if (prep) {
    for (const p of plan.retire) { const abs = join(TARGET, ...p.split('/')); if (existsSync(abs)) { rmSync(abs, { force: true }); removed.push(p); } }
    console.log(`[adapt-scan] 已预置根清单（写入 ${written.length} 个文件：${written.join('、') || '无变更'}${removed.length ? `，退出已核旧桥 ${removed.length} 个` : ''}），`
      + '已合入 docs.post_check 稳定登记并保留业务登记；可直接执行项目级 framework-init（CREATE/UPDATE）生成／刷新宿主桥');
    process.exit(0);
  }
  for (const item of adapterPlan.copy) { const to = join(TDIR, ...ADAPTER_SCRIPTS.split('/'), ...item.rel.split('/')); mkdirSync(dirname(to), { recursive: true }); copyFileSync(item.srcAbs, to); written.push(`${ADAPTER_SCRIPTS}/${item.rel}`); }
  for (const p of adapterPlan.removeFlat) { const abs = join(TDIR, ...p.split('/')); if (existsSync(abs)) { rmSync(abs, { force: true }); removed.push(p); } }
  for (const p of legacyOwn) {
    const abs = join(TDIR, ...p.split('/'));
    if (existsSync(abs)) { rmSync(abs, { force: true }); removed.push(p); }
  }
  for (const d of LEGACY_DIRS) pruneEmpty(join(TDIR, d), true);
  {
    const missing = missingGitignoreLines(TARGET);
    if (usageBlockedBy(TARGET).startsWith('.gitignore:')) missing.push(`!/${USAGE.record}`);
    if (appendGitignoreLines(TARGET, missing).length) written.push('.gitignore');
  }
  let entries;
  try { entries = entryMaterialize(TARGET, plan.retire, PKG_SKILLS); } catch (e) {
    die(`宿主入口物化失败（${e.message}）：已写入 ${written.length} 个文件，用 git 查看并处理`, 1);
  }
  written.push(...entries.written);
  removed.push(...entries.removed);
  entries.warnings.forEach(w => console.error(`[adapt-scan] 已知限制：${w}`));
  if (entries.problems.length) {
    console.error(`[adapt-scan] 宿主入口物化后核对不符 ${entries.problems.length} 处：`);
    entries.problems.forEach(p => console.error(`  ${p}`));
    die(`已写入 ${written.length} 个文件：用 git 查看这次的改动并处理`, 1);
  }
  const usage = await ensureUsage();
  if (!written.length && !removed.length) {
    console.log('[adapt-scan] 机制已在包的版本上，本次已重新核对宿主入口、知识可读与对接状态');
  } else {
    console.log(`[adapt-scan] ${usage.ok ? `${STATE === 'fresh' ? '首次安装' : STATE === 'legacy_upgrade' ? '旧混装升级' : '升级'}完成` : '机制文件写完，适配没有全部完成（见下）'}：`
      + `写入 ${written.length} 个文件，清除 ${removed.length} 个旧文件`);
    if (removed.length) removed.forEach(p => console.log(`  - ${p}`));
  }
  usage.lines.forEach(l => console.log(l));
  if (HOOKS_OFF) console.log(HOOKS_OFF);
  const followOk = await printFollowUp();
  process.exit(usage.ok && followOk ? 0 : 1);
}

// ── --check ───────────────────────────────────────────────────────────────
const bad = [];
const chkDoc = existsSync(tgtManifest) ? (parseYaml(read(tgtManifest)) ?? {}) : {};
const chkLegacy = legacyState(chkDoc, manifestRefs(chkDoc));
for (const d of LEGACY_DIRS) {
  const left = chkLegacy.retireOwn.filter(p => p.startsWith(`${d}/`));
  if (left.length) bad.push(`① 扩展根残留旧机制文件（${d}/ 共 ${left.length} 个，如 ${left[0]}）——跑 --apply 退出旧布局`);
}
const scriptsAt = join(BASE_DIR, 'skills', 'story', 'scripts');
if (existsSync(scriptsAt)) {
  for (const e of readdirSync(scriptsAt, { withFileTypes: true })) {
    if (e.isDirectory()) {
      if (!['core', '__pycache__'].includes(e.name)) bad.push(`① base/skills/story/scripts/ 只应含 core/：发现 ${e.name}`);
    } else bad.push(`① base/skills/story/scripts/ 根下有独立文件：${e.name}`);
  }
}
if (IS_PLUGIN_20) {
  if (!existsSync(BIZ_MANIFEST)) bad.push(`② 目标没有 ${BIZ_KNOWLEDGE_MANIFEST}：跑 --apply 建立业务知识清单`);
  else if (TARGET_ADAPTATION.error) bad.push(`② 业务知识清单不合法：${TARGET_ADAPTATION.error}`);
} else if (existsSync(tgtManifest)) {
  const tgtText = read(tgtManifest);
  if (lf(composeManifest(PKG_MANIFEST_TEXT, tgtText, freshIdentity(TARGET))) !== lf(tgtText)) {
    bad.push('② 根 manifest.yaml 不是由当前 base/package-manifest.yaml 按所有权合成的——跑 --apply 重新合成');
  }
  if (!existsSync(join(TDIR, ADAPTATION))) bad.push(`② 目标没有 ${ADAPTATION}：跑 --apply 写上`);
} else {
  bad.push('② 目标没有 manifest.yaml：这个仓还没装过，跑 --apply');
}
if (IS_PLUGIN_20) {
  for (const p of pluginEntryProblems()) bad.push(`③ 宿主入口：${p}`);
} else {
  try {
    for (const p of entryCheck(TARGET, PKG_SKILLS).problems) bad.push(`③ 宿主入口：${p}——跑 --apply 物化`);
  } catch (e) {
    bad.push(`③ 宿主入口核不了：${e.message}`);
  }
}
for (const line of missingGitignoreLines(TARGET)) bad.push(`④ 工作件没被 .gitignore 挡住：补一行 ${line}`);
const blocked = usageBlockedBy(TARGET);
if (blocked) bad.push(`④ 使用记录 ${USAGE.record} 被 ${blocked} 挡住：它归目标，要能随普通 git add 入库`);
if (IS_PLUGIN_20 && existsSync(join(TDIR, 'devops', '.adapt'))) {
  const ed = extDir(TARGET).replace(/\\/g, '/').replace(/^\/+|\/+$/g, '');
  const gi = join(TDIR, 'devops', '.adapt', '.gitignore');
  if (!existsSync(gi) || lstatSync(gi).isSymbolicLink() || !lstatSync(gi).isFile() || !readFileSync(gi).equals(Buffer.from('*\n'))) {
    bad.push(`④ 插件临时工作目录 ${ed}/devops/.adapt/.gitignore 缺失或内容非预期（期望仅一行 * 加 LF 行尾）——请修正或重跑 --apply`);
  } else if (repoInfo(TARGET).ok && !git(TARGET, ['check-ignore', '-q', '--no-index', `${ed}/devops/.adapt/_probe.tmp`]).ok) {
    bad.push(`④ 插件临时工作目录 ${ed}/devops/.adapt/ 未被 Git 忽略：请检查 ${ed}/devops/.adapt/.gitignore`);
  }
}
const u = await usageWriter(BASE_DIR, 'inspect');
if (!u.ok) bad.push(`④ 使用记录：${(u.errors ?? []).join('；')}——缺了跑 --apply 建立；坏了修好后重验，不重置成空表`);
const kc = await knowledgeCheck();
if (kc.status !== 'PASS') bad.push(`⑤ 目标知识不可读：${kc.problems.join('；')}`);
const kMig = pendingKnowledgeState();
if (kMig.conflicts.length) bad.push(`⑤ 待迁旧知识或业务清单异常：${kMig.conflicts.join('；')}`);
if (kMig.pending.length) {
  bad.push(`⑤ 仍有 ${kMig.pending.length} 项合法旧知识未在 devops/knowledge/manifest.yaml 登记（${kMig.pending.join('、')}）——完成登记或显式停用后重跑 --apply 与 --check`);
}
const ad = adaptersStatus();
const adGap = adapterGap(ad);
if (adGap) bad.push(`⑥ ${adGap}`);
if (HOOKS_OFF) console.log(HOOKS_OFF);
if (bad.length) {
  console.error(`[adapt-scan] 核对不符 ${bad.length} 处：`);
  bad.forEach(b => console.error(`  ${b}`));
  process.exit(1);
}
console.log(`[adapt-scan] 核对通过（仅核安装结构、知识可读、无待登记旧知识与对接就位；不含游标签收）：base 布局与根 manifest 一致 / 宿主入口指向 base/skills / 使用记录合法 / `
  + `知识可读（${kc.files.length} 份，摘要 ${kc.digest}，审查 ${kc.review?.status ?? 'unknown'}/${kc.review?.source ?? 'none'}） / 对接层 ${ad.status}（${ad.dir}）`);
