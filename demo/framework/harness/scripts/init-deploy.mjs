#!/usr/bin/env node
// init-deploy.mjs — 把已解压的 Maison 发布件放进工程的 framework/。
//
// 从目标版本自己的目录运行，只用 Node 自带模块，不需要先装依赖。默认只看不写，--execute 才动手。
// 下载和来源由发行方负责；这里保证包和同批清单对得上，落进工程的每个字节都在清单里。
import { createHash } from 'node:crypto';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';

const SELF = fileURLToPath(import.meta.url);
const MANIFEST = 'RELEASE-MANIFEST.json';
const SIDECAR = 'RELEASE-MANIFEST.sha256';
const BACKUP = '.framework-backup'; // 和初始化、工程自己的备份共用，别人的东西一律不碰
const UNFINISHED = 'init-deploy.unfinished'; // 移走旧目录之前写下新目录的清单摘要，换完就删
const CROSS_HOST_LOCK_MS = 90 * 60 * 1000; // 与 goal-run-lock.ts 的 STALE_LOCK_MS 一致

const sha256 = bytes => createHash('sha256').update(bytes).digest('hex');
const lf = bytes => Buffer.from(bytes.toString('latin1').replace(/\r\n/g, '\n'), 'latin1');
const inside = (child, parent) => { const rel = path.relative(parent, child); return !rel.startsWith('..') && !path.isAbsolute(rel); };
const some = list => `${list.slice(0, 5).join('、')}${list.length > 5 ? ` 等 ${list.length} 个` : ''}`;
const kindOf = file => fs.lstatSync(file, { throwIfNoEntry: false });
const real = file => fs.realpathSync.native(file); // 盘符大小写和 8.3 短路径也归一

function readJson(file, label) {
  try {
    const value = JSON.parse(fs.readFileSync(file, 'utf8'));
    if (value && typeof value === 'object' && !Array.isArray(value)) return value;
    throw new Error('内容不是 JSON 对象');
  } catch (error) { throw new Error(`${label}（${file}）读不成：${error.message}`); }
}

/** 目录下的所有文件；node_modules 从不属于发布件，不进去。链接只登记，不跟进去。 */
function filesUnder(root, rel = '') {
  return fs.readdirSync(path.join(root, rel), { withFileTypes: true }).flatMap(entry => {
    const child = rel ? `${rel}/${entry.name}` : entry.name;
    if (entry.name === 'node_modules') return [];
    return entry.isDirectory() ? filesUnder(root, child) : [child];
  });
}

/** 包内清单：身份加逐文件摘要。sidecar 对不上说明清单本身不完整。 */
function readManifest(root) {
  const file = path.join(root, MANIFEST);
  if (!kindOf(file)?.isFile()) throw new Error(`${root} 里没有 ${MANIFEST}，不是发布件。源码仓或 DevKit 要先构建出发布件再部署。`);
  const bytes = lf(fs.readFileSync(file));
  const doc = readJson(file, '发布清单');
  const listed = new Map();
  for (const entry of Array.isArray(doc.files) ? doc.files : []) {
    const rel = entry?.path;
    if (typeof rel !== 'string' || !rel || rel !== path.posix.normalize(rel) || /^(?:\/|\.\.?(?:\/|$))|[\\:]/.test(rel) || !/^[0-9a-f]{64}$/.test(entry.sha256)) {
      throw new Error(`发布清单里有不合法的条目：${JSON.stringify(entry)}`);
    }
    listed.set(rel, entry.sha256);
  }
  const sidecar = path.join(root, SIDECAR);
  const sha = sha256(bytes);
  if (!listed.size || !kindOf(sidecar)?.isFile() || fs.readFileSync(sidecar, 'utf8').trim() !== sha) throw new Error(`${MANIFEST} 和 ${SIDECAR} 对不上，发布件不完整`);
  return { listed, identity: { version: doc.version, source_commit: doc.source_commit, built_at: doc.built_at, manifest_sha256: sha } };
}

/** 一个目录和一份清单差在哪。只有换行不同的单列，不算改动；运行时产物不算多出来的文件。 */
function compare(root, listed, isRuntime) {
  const found = { changed: [], missing: [], extra: [], eol: [] };
  for (const [rel, sum] of listed) {
    const file = path.join(root, rel);
    if (!kindOf(file)?.isFile()) { found.missing.push(rel); continue; }
    const bytes = fs.readFileSync(file);
    if (sha256(bytes) !== sum) (sha256(lf(bytes)) === sum ? found.eol : found.changed).push(rel);
  }
  found.extra = filesUnder(root).filter(rel => !listed.has(rel) && rel !== MANIFEST && rel !== SIDECAR && !isRuntime(rel));
  return found;
}

/** 还在跑的任务。和运行锁同一口径：本机看进程在不在，别的机器看最近有没有更新。 */
function runningTasks(projectRoot, featuresDir) {
  const root = path.resolve(projectRoot, featuresDir);
  if (!inside(root, projectRoot) || !kindOf(root)?.isDirectory()) return [];
  return filesUnder(root).filter(rel => /(?:^|\/)\.(?:feature|runner)\.lock$/.test(rel)).filter(rel => {
    let lock;
    try { lock = JSON.parse(fs.readFileSync(path.join(root, rel), 'utf8')); } catch { return false; }
    if (lock?.hostname !== os.hostname()) return Date.now() - Date.parse(lock?.updated_at) < CROSS_HOST_LOCK_MS;
    try { return lock.pid > 0 && process.kill(lock.pid, 0); } catch (error) { return error.code === 'EPERM'; }
  }).map(rel => path.posix.join(featuresDir.replace(/\\/g, '/'), rel));
}

/**
 * 本工具换到一半停下的那一次：旧目录已经移走，新目录还没就位。
 * 只认自己留下的记录，而且记录要和旁边的新目录对得上；目录名叫什么都不算数。
 */
const unfinishedIn = backups => (kindOf(backups) ? fs.readdirSync(backups).sort().reverse() : []).map(name => path.join(backups, name)).find(dir => {
  try {
    return kindOf(path.join(dir, 'framework')).isDirectory()
      && fs.readFileSync(path.join(dir, UNFINISHED), 'utf8').trim() === readManifest(path.join(dir, 'next')).identity.manifest_sha256;
  } catch { return false; }
});

/** 只读：来源可不可信、工程里现在是什么、要做什么、什么会拦下来。来源本身有问题直接抛出。 */
export async function inspectDeploy({ projectRoot, manifestFile, zipFile, sourceRoot = path.resolve(path.dirname(SELF), '../..') }) {
  if (!fs.statSync(projectRoot, { throwIfNoEntry: false })?.isDirectory()) throw new Error(`工程目录不存在：${projectRoot}`);
  const project = real(projectRoot);
  const source = real(sourceRoot);
  const dest = path.join(project, 'framework');
  const target = kindOf(dest);
  const release = readManifest(source);
  const inPlace = Boolean(target) && real(dest) === source;

  // 来源逐文件核完，才加载它自带的运行产物判定
  const broken = inPlace ? [] : [...release.listed].filter(([rel, sum]) => {
    const file = path.join(source, rel);
    return !kindOf(file)?.isFile() || !inside(real(file), source) || sha256(fs.readFileSync(file)) !== sum;
  }).map(([rel]) => rel);
  if (broken.length) throw new Error(`发布件内容和清单对不上，不能部署：${some(broken)}。请重新解压或重新获取。`);
  const { loadRuntimeArtifactPolicy, isWriteAllowedPath } = await import(pathToFileURL(path.join(source, 'agents/shared/guard-framework-write-core.mjs')).href);
  const policy = loadRuntimeArtifactPolicy(source);
  const isRuntime = rel => isWriteAllowedPath(rel, policy);

  const plan = { action: 'install', blocked: [], project, source, dest, release: release.identity, current: null, differences: null, own_changes: null, interrupted: null };
  if (inPlace) {
    const own = compare(source, release.listed, isRuntime);
    return { ...plan, action: 'in-place', current: release.identity, own_changes: own,
      blocked: own.missing.length ? [`工程里的 framework/ 缺少清单里的 ${some(own.missing)}，不完整。请把发布件解压到工程外，从那里重新部署。`] : [] };
  }
  const extra = compare(source, release.listed, isRuntime).extra;
  if (extra.length) throw new Error(`解压目录里有清单之外的文件：${some(extra)}。请解压到一个空目录再试。`);
  if (!manifestFile) throw new Error('缺少 --manifest：请给出和这份发布件同批的 framework-<版本>.manifest.json');
  const outer = readJson(manifestFile, '同批清单');
  if (outer.inZipManifest?.sha256 !== release.identity.manifest_sha256) throw new Error(`同批清单和这份发布件不是一对（清单记录 ${outer.version ?? '未知版本'} / ${String(outer.inZipManifest?.sha256 ?? '无摘要').slice(0, 12)}，发布件是 ${release.identity.version} / ${release.identity.manifest_sha256.slice(0, 12)}）。请换成一起发布的那份。`);
  if (zipFile && sha256(fs.readFileSync(zipFile)) !== outer.sha256) throw new Error(`ZIP 和同批清单对不上：${zipFile}`);
  if (inside(source, dest) || inside(project, source)) throw new Error('发布件要解压到工程的 framework/ 之外，工程也不能放在解压目录里');

  const backups = path.join(project, BACKUP);
  for (const place of [dest, backups]) if (kindOf(place) && !kindOf(place).isDirectory()) plan.blocked.push(`${path.basename(place)} 是链接或文件，不是普通目录，不替换它`);
  if (plan.blocked.length) return plan;

  if (!target) plan.interrupted = unfinishedIn(backups) ?? null;
  const now = target ? dest : plan.interrupted && path.join(plan.interrupted, 'framework');

  if (now && fs.readdirSync(now).length) {
    if (!fs.existsSync(path.join(now, MANIFEST)) && !fs.existsSync(path.join(now, 'harness/harness-runner.ts'))) {
      plan.blocked.push('工程里的 framework/ 不像 Maison 发布件，可能是你们自己的目录，不替换它');
      return plan;
    }
    plan.differences = compare(now, release.listed, isRuntime);
    let own;
    try { own = readManifest(now); } catch { /* 更早的版本没有清单，或清单已不完整：分不出哪些是自己改的 */ }
    if (own) { plan.current = own.identity; plan.own_changes = compare(now, own.listed, isRuntime); }
    const { changed, missing, extra: stale } = plan.differences;
    const same = own?.identity.manifest_sha256 === release.identity.manifest_sha256 && !changed.length && !missing.length && !stale.length;
    plan.action = same && !plan.interrupted ? 'none' : 'replace';
  }

  if (plan.action === 'none') return plan;
  const configFile = path.join(project, 'framework.config.json');
  let config = {};
  if (kindOf(configFile)) {
    try { config = readJson(configFile, 'framework.config.json'); } catch (error) { plan.blocked.push(`${error.message}。先修好它再部署。`); return plan; }
    const profile = config.project_profile?.name ?? 'hmos-app'; // 早先没写平台的配置只可能是它
    if (!release.listed.has(`profiles/${profile}/profile.yaml`)) plan.blocked.push(`工程用的平台 ${profile} 不在这份发布件里。请换成包含它的发布件，或先改 project_profile.name。`);
    const gone = (Array.isArray(config.materialized_adapters) ? config.materialized_adapters : []).filter(name => !release.listed.has(`agents/${name}/adapter.yaml`));
    if (gone.length) plan.blocked.push(`工程用的客户端 ${gone.join('、')} 不在这份发布件里。请换成包含它的发布件，或先从 materialized_adapters 去掉。`);
  }
  const running = runningTasks(project, typeof config.paths?.features_dir === 'string' ? config.paths.features_dir : 'doc/features');
  if (running.length) plan.blocked.push(`还有任务在跑（${some(running)}），等它结束或停下再换`);
  return plan;
}

/** 目录改名。刚写完的文件可能被杀毒或索引短暂占用，稍等再试几次；一直占用就把原错误抛出去。 */
function move(from, to) {
  for (let left = 8; ; left -= 1) {
    try { fs.renameSync(from, to); return; } catch (error) {
      if (!left || !['EPERM', 'EACCES', 'EBUSY'].includes(error.code)) throw error;
      Atomics.wait(new Int32Array(new SharedArrayBuffer(4)), 0, 0, 250);
    }
  }
}

/** 装好的依赖只跟依赖声明有关：声明没变就带到新目录，不用重装。 */
function carryDependencies(from, to) {
  const declared = root => { const pkg = readJson(path.join(root, 'harness/package.json'), 'harness/package.json'); return JSON.stringify([pkg.dependencies, pkg.devDependencies, pkg.optionalDependencies, pkg.overrides]); };
  try {
    if (!kindOf(path.join(from, 'harness/node_modules')) || declared(from) !== declared(to)) return false;
    move(path.join(from, 'harness/node_modules'), path.join(to, 'harness/node_modules'));
    if (kindOf(path.join(from, 'harness/package-lock.json'))) move(path.join(from, 'harness/package-lock.json'), path.join(to, 'harness/package-lock.json'));
    return true;
  } catch { return false; } // 带不过去就照常重装
}

/** 收走一次部署自己的暂存和记录，再收空目录。只能用在本次新建的、或记录已核对过的目录上。 */
function discardStaging(dir) {
  fs.rmSync(path.join(dir, 'next'), { recursive: true, force: true });
  fs.rmSync(path.join(dir, UNFINISHED), { force: true });
  for (const empty of [dir, path.dirname(dir)]) try { fs.rmdirSync(empty); } catch { return; } // 里面还有东西就留着
}

/** 按 inspectDeploy 的结论动手：同盘暂存 → 旧目录整个移走 → 新目录就位。任何一步失败都回到原样。 */
export function deploy(plan) {
  if (plan.blocked.length || !['install', 'replace'].includes(plan.action)) throw new Error('这个计划不能执行');
  const { source, dest } = plan;
  const backups = path.join(plan.project, BACKUP);
  if (plan.interrupted) { move(path.join(plan.interrupted, 'framework'), dest); discardStaging(plan.interrupted); }

  // 目录由本次新建，里面的东西才能确定是本次的
  const stamp = new Date().toISOString().replace(/[:T]/g, '-').replace(/\.\d+Z$/, 'Z');
  fs.mkdirSync(backups, { recursive: true });
  let kept;
  for (let n = 1; !kept; n += 1) {
    const dir = path.join(backups, n === 1 ? stamp : `${stamp}-${n}`);
    try { fs.mkdirSync(dir); kept = dir; } catch (error) { if (error.code !== 'EEXIST') throw error; }
  }
  const next = path.join(kept, 'next');
  const old = kindOf(dest) ? path.join(kept, 'framework') : undefined;
  try {
    const { listed, identity } = readManifest(source);
    if (identity.manifest_sha256 !== plan.release.manifest_sha256) throw new Error('发布件在检查之后变了，请重新检查');
    for (const [rel, sum] of listed) {
      const bytes = fs.readFileSync(path.join(source, rel));
      if (sha256(bytes) !== sum) throw new Error(`发布件在检查之后变了：${rel}`);
      fs.mkdirSync(path.dirname(path.join(next, rel)), { recursive: true });
      fs.writeFileSync(path.join(next, rel), bytes);
    }
    for (const rel of [MANIFEST, SIDECAR]) fs.copyFileSync(path.join(source, rel), path.join(next, rel));
    if (old) {
      fs.writeFileSync(path.join(kept, UNFINISHED), `${identity.manifest_sha256}\n`);
      try { move(dest, old); } catch (error) {
        throw new Error(`framework/ 正被占用，换不了（${error.code}）。关掉停在里面的终端、编辑器和正在跑的任务，再执行一次。`);
      }
    }
    try { move(next, dest); } catch (error) {
      if (old) try { move(old, dest); } catch (again) {
        throw new Error(`新目录没放好，旧目录也没能移回（${again.code}）。旧目录完整保存在 ${old}，再执行一次会先把它放回来。`);
      }
      throw new Error(`新目录没放好（${error.code}）`);
    }
  } catch (error) {
    // 旧目录还在备份里时，记录和暂存都留着，下次执行凭它们恢复
    if (!old || kindOf(dest)) try { discardStaging(kept); } catch { /* 收不走就留着，不盖住真正的原因 */ }
    throw error;
  }
  try { discardStaging(kept); } catch { /* 新目录已就位，记录没删掉也不会再被当成没换完 */ }
  return { backup: old ? path.relative(plan.project, old).split(path.sep).join('/') : null, dependencies: old && carryDependencies(old, dest) ? 'kept' : 'install' };
}

const describe = id => id ? `${id.version}，构建于 ${id.built_at ?? '未知时间'}，来源提交 ${String(id.source_commit ?? '未知').slice(0, 12)}，清单 ${id.manifest_sha256.slice(0, 12)}` : '';

export function render(plan, result) {
  const lines = [`发布件：${plan.source}`, `  ${describe(plan.release)}`, `工程：${plan.project}`];
  const { differences: diff, own_changes: own } = plan;
  if (plan.current) lines.push(`  现有 framework/：${describe(plan.current)}`);
  else lines.push(diff ? '  现有 framework/：没有完整的发布清单，认不出是哪个构建' : '  还没有 framework/');
  if (plan.interrupted) lines.push(`  上次换到一半停了，旧目录在 ${path.join(plan.interrupted, 'framework')}；执行时先放回去再重新替换`);
  const mine = own ? [...own.changed, ...own.missing, ...own.extra] : [];
  if (mine.length) lines.push(`  和它自己的清单相比，有 ${mine.length} 个文件改过、删过或多出来：${some(mine)}`);
  if (own?.eol.length) lines.push(`  另有 ${own.eol.length} 个文件只是换行不同，不算改动`);

  if (plan.action === 'in-place') lines.push('', '发布件就在工程里，不替换自己，也没有改动任何文件。');
  else if (plan.action === 'none') lines.push('', '工程里已经是这个构建，内容完整，不用替换。');
  else if (result) {
    lines.push('', `已放好 ${plan.dest}。`);
    if (result.backup) lines.push(`旧目录整个保存在 ${result.backup}${mine.length ? '，上面列出的改动也在里面，需要的请自己并回' : ''}。它不属于工程内容，不要提交。`);
  } else {
    lines.push('', plan.action === 'install' ? `要做的：放入 ${plan.dest}` : `要做的：整个替换 ${plan.dest}`);
    if (diff) lines.push(`  内容不同 ${diff.changed.length} 个，新增 ${diff.missing.length} 个，不再包含 ${diff.extra.length} 个`, `  旧目录整个移到 ${BACKUP}/<时间>/framework，不删除`);
    lines.push('  不动 framework.config.json、framework.local.json、客户端入口、需求资料和插件');
  }
  if (plan.blocked.length) lines.push('', '现在不能部署，没有改动任何文件：', ...plan.blocked.map(reason => `- ${reason}`));
  else if (!result && ['install', 'replace'].includes(plan.action)) lines.push('', '以上只是预览，没有改动任何文件。确认后加 --execute 再运行一次。');
  else {
    lines.push('', '接着初始化（到工程根另起进程，用新目录里的脚本）：');
    if (result && result.dependencies === 'install') lines.push('  1. 在 framework/harness 里运行 npm install', '  2. 按 framework/skills/project/framework-init/SKILL.md 继续');
    else lines.push(`  按 framework/skills/project/framework-init/SKILL.md 继续${result ? '。依赖声明没变，已沿用装好的依赖' : ''}`);
  }
  return `${lines.join('\n')}\n`;
}

async function main(argv) {
  const options = {};
  const names = { '--project-root': 'projectRoot', '--manifest': 'manifestFile', '--zip': 'zipFile' };
  for (let i = 0; i < argv.length; i += 1) {
    if (argv[i] === '--execute' || argv[i] === '--json') options[argv[i].slice(2)] = true;
    else if (names[argv[i]] && argv[i + 1]) { options[names[argv[i]]] = path.resolve(argv[i + 1]); i += 1; }
    else throw new Error(`不认识或缺少值的参数：${argv[i]}`);
  }
  if (!options.projectRoot) throw new Error('用法：node <解压目录>/framework/harness/scripts/init-deploy.mjs --project-root <工程根> --manifest <同批清单> [--zip <发布件.zip>] [--execute] [--json]');
  const plan = await inspectDeploy(options);
  const act = options.execute && !plan.blocked.length && ['install', 'replace'].includes(plan.action);
  const result = act ? deploy(plan) : undefined;
  process.stdout.write(options.json ? `${JSON.stringify({ ...plan, result: result ?? null }, null, 2)}\n` : render(plan, result));
  return plan.blocked.length ? 1 : 0;
}

if (process.argv[1] && real(process.argv[1]) === real(SELF)) {
  main(process.argv.slice(2)).then(code => { process.exitCode = code; }, error => {
    process.stderr.write(`没有部署：${error.message}\n`);
    process.exitCode = 1;
  });
}
