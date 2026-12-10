#!/usr/bin/env node
/**
 * 使用记录：`doc/usage.json` 与 `<需求根>/.usage-id` 的唯一写入者。
 * 保持 schema:1、两阶段去重、OS 文件锁+原子替换、原生 closure_commit/fresh 校验与 timing_gap 披露；
 * 仅被实际工作入口调用，查询（status/stats）与只读预览/制卡（--prepare-only/--read-obligations）零写入。
 */
import * as fs from 'node:fs';
import * as path from 'node:path';
import { execFileSync } from 'node:child_process';
import { fileURLToPath, pathToFileURL } from 'node:url';
import { featureDir as resolveFeatureDir, phaseReportsDir, phaseEvidence } from '../../../../hooks/shared/framework-access.mjs';
import { featureRoot as configFeatureRoot } from '../../../../hooks/shared/paths.mjs';

const HERE = path.dirname(fileURLToPath(import.meta.url));
const BASE_ROOT = path.resolve(HERE, '..', '..', '..', '..');
export const CONTRACT = JSON.parse(fs.readFileSync(path.join(BASE_ROOT, 'skills', 'story', 'contracts', 'usage.json'), 'utf8'));
export const SCHEMA = CONTRACT.schema;
export const STEPS = CONTRACT.steps;
export const UPDATE = 'story update';
export const PHASES = ['spec', 'plan', 'coding', 'review', 'ut', 'testing'];
const ACTIONS = ['init', 'begin', 'refresh', 'finalize', 'close', 'ensure', 'inspect'];
const NODE_FIELDS = ['ext', 'fw', 'agent', 'model', 'steps'];
const STAMP_RE = /^\d{8}T\d{6}\.\d{3}Z$/;
const KEY_RE = /^(.+)-(\d{8}T\d{6}\.\d{3}Z)$/;
const OLD_MSG = '旧合同的使用记录（编号直作键，或含 name/version/features、start/verdict/completed/last_result）：'
  + '本版不支持，也不自动转换——旧版进行中的需求在旧版收口，或从 init 重起；原文件不改写';
const LOCK_WAIT_MS = Number(process.env.USAGE_LOCK_WAIT_MS || 10000);
const SLEEP_BUF = new Int32Array(new SharedArrayBuffer(4));
const sleepMs = ms => Atomics.wait(SLEEP_BUF, 0, 0, ms);
const clone = v => JSON.parse(JSON.stringify(v));

let customClock = null, customWriter = null;
export const setClockForTests = fn => { customClock = typeof fn === 'function' ? fn : null; };
export const setWriterForTests = fn => { customWriter = typeof fn === 'function' ? fn : null; };
function nowDate() {
  if (customClock) return new Date(customClock());
  return process.env.USAGE_NOW_ISO ? new Date(process.env.USAGE_NOW_ISO) : new Date();
}
export const iso = (d = nowDate()) => d.toISOString();
const toMoment = v => {
  if (typeof v !== 'string' || !v.trim()) return null;
  if (!/(?:Z|[+-]\d{2}:\d{2})$/i.test(v.trim())) return null;
  const ms = Date.parse(v);
  return Number.isNaN(ms) ? null : new Date(ms);
};

export class UsageError extends Error {}

function readFeaturesDirRel(projectRoot) {
  try {
    const cfg = JSON.parse(fs.readFileSync(path.join(projectRoot, 'framework.config.json'), 'utf8'));
    const f = cfg?.paths?.features_dir;
    if (typeof f === 'string' && f.trim()) return f.trim().replace(/\\/g, '/').replace(/^\/+|\/+$/g, '');
  } catch {}
  return 'doc/features';
}

const recordPath = projectRoot => path.join(projectRoot, ...CONTRACT.record.split('/'));
const statePathOf = projectRoot => path.join(projectRoot, ...readFeaturesDirRel(projectRoot).split('/'), CONTRACT.state_file);

function resolveReqDir(projectRoot, feature) {
  if (String(feature).includes('::') || String(feature).startsWith('cu-')) {
    const dir = resolveFeatureDir(projectRoot, feature);
    if (!dir) throw new UsageError(`Feature ${feature} 的原生身份认不出`);
    return dir;
  }
  return configFeatureRoot(projectRoot, feature);
}

function withLock(recPath, fn) {
  const lock = path.join(path.dirname(recPath), `${path.basename(recPath)}.lock`);
  const held = `${lock}.held`;
  try {
    fs.mkdirSync(path.dirname(lock), { recursive: true });
    if (fs.existsSync(lock) && (fs.statSync(lock).isDirectory() || !(fs.statSync(lock).mode & 0o200))) throw new UsageError(`${path.basename(lock)} 打不开（只读权限或被目录占用）`);
    const fd = fs.openSync(lock, 'a+');
    fs.closeSync(fd);
  } catch (e) {
    if (e instanceof UsageError) throw e;
    throw new UsageError(`${path.basename(lock)} 打不开（${e.message}）：原记录没动，修好目录或文件权限后重跑原操作即可补记`);
  }
  const deadline = Date.now() + LOCK_WAIT_MS;
  while (true) {
    try {
      const hfd = fs.openSync(held, 'wx');
      fs.closeSync(hfd);
      break;
    } catch (e) {
      if (e.code !== 'EEXIST') throw new UsageError(`${path.basename(lock)} 打不开（${e.message}）`);
      if (Date.now() > deadline) throw new UsageError(`${path.basename(recPath)} 正被另一次记录占用：稍后重跑原操作即可重试`);
      sleepMs(30);
    }
  }
  try { return fn(); } finally {
    try { fs.unlinkSync(held); } catch {}
  }
}

export function writeJsonAtomic(filePath, data) {
  if (customWriter) { customWriter(filePath, data); return; }
  const base = path.basename(filePath);
  const tmp = path.join(path.dirname(filePath), `${base.startsWith('.') ? '' : '.'}${base}.${process.pid}.${Date.now()}.tmp`);
  try {
    fs.mkdirSync(path.dirname(filePath), { recursive: true });
    fs.writeFileSync(tmp, Buffer.from(`${JSON.stringify(data, null, 2)}\n`, 'utf8'));
    fs.renameSync(tmp, filePath);
  } catch (e) {
    try { if (fs.existsSync(tmp)) fs.unlinkSync(tmp); } catch {}
    throw new UsageError(`${base} 写不进去（${e.message}）：原文件保持不变，修好环境后重跑原操作即可补记`);
  }
}

function shapeProblems(reqs) {
  let old = false;
  const bad = [];
  const isText = v => v === null || typeof v === 'string';
  const isCount = (v, low) => Number.isInteger(v) && v >= low;
  for (const [key, node] of Object.entries(reqs)) {
    if (!node || typeof node !== 'object' || Array.isArray(node)) { bad.push(`${key} 不是对象`); continue; }
    const steps = node.steps, rows = steps && typeof steps === 'object' && !Array.isArray(steps) ? Object.values(steps) : [];
    if (!KEY_RE.test(key) || ['name', 'version', 'features'].some(f => f in node)
      || rows.some(r => r && typeof r === 'object' && ['start', 'verdict', 'completed', 'last_result'].some(f => f in r))) {
      old = true; continue;
    }
    for (const f of NODE_FIELDS) if (!(f in node)) bad.push(`${key} 缺 ${f}`);
    for (const f of Object.keys(node)) if (!NODE_FIELDS.includes(f)) bad.push(`${key} 有合同外的字段 ${f}`);
    for (const f of ['ext', 'fw', 'agent', 'model']) if (f in node && !isText(node[f])) bad.push(`${key}.${f} 应为文字或 null`);
    if (!steps || typeof steps !== 'object' || Array.isArray(steps)) { bad.push(`${key}.steps 不是对象`); continue; }
    for (const [step, row] of Object.entries(steps)) {
      const where = `${key}.steps.${step}`;
      const allowed = step === UPDATE ? ['spent', 'rounds'] : ['spent'];
      if (!STEPS.includes(step)) bad.push(`${key}.steps 有合同外的步骤 ${step}`);
      else if (!row || typeof row !== 'object' || Array.isArray(row) || Object.keys(row).some(k => !allowed.includes(k))) {
        bad.push(`${where} 只能有 ${[...allowed].sort().join(' / ')}`);
      } else if ('spent' in row && !isCount(row.spent, 0)) bad.push(`${where}.spent 应为非负整数秒`);
      else if ('rounds' in row && !isCount(row.rounds, 1)) bad.push(`${where}.rounds 应为正整数`);
    }
  }
  return [old, bad];
}

function parseUsage(raw, name) {
  let text;
  try {
    text = new TextDecoder('utf-8', { fatal: true }).decode(raw);
  } catch (e) { throw new UsageError(`${name} 不是 UTF-8 文本（${e.message}）`); }
  if (/^(?:<<<<<<<|=======|>>>>>>>)/m.test(text)) {
    throw new UsageError(`${name} 里有合并冲突标记：按 Git 正常解决冲突后重跑，同一需求的 spent 不自动相加`);
  }
  let data;
  try { data = JSON.parse(text); } catch (e) { throw new UsageError(`${name} 不是合法 JSON（${e.message}）：修好后重跑，不会把它重置成空表`); }
  if (!data || typeof data !== 'object' || Array.isArray(data) || data.schema !== SCHEMA
    || !data.requirements || typeof data.requirements !== 'object' || Array.isArray(data.requirements)) {
    throw new UsageError(`${name} 不是 schema ${SCHEMA} 的使用记录：不支持的格式不改写`);
  }
  const [old, bad] = shapeProblems(data.requirements);
  if (old) throw new UsageError(`${name} 是${OLD_MSG}`);
  if (bad.length) {
    const cPath = path.join(BASE_ROOT, 'skills', 'story', 'contracts', 'usage.json').replace(/\\/g, '/');
    throw new UsageError(`${name} 的节点不合合同（${bad.slice(0, 5).join('；')}${bad.length > 5 ? ' 等' : ''}）：字段合同见 ${cPath}，修好后重跑，原文件不改写`);
  }
  return data;
}

export function snapshot(recFile) {
  if (!fs.existsSync(recFile)) return { raw: Buffer.alloc(0), data: { schema: SCHEMA, requirements: {} } };
  let raw;
  try { raw = fs.readFileSync(recFile); } catch (e) { throw new UsageError(`${path.basename(recFile)} 读不出（${e.message}）`); }
  return { raw, data: parseUsage(raw, path.basename(recFile)) };
}
const loadUsage = recFile => snapshot(recFile).data;

function loadState(stFile) {
  if (!fs.existsSync(stFile)) return {};
  try {
    const data = JSON.parse(fs.readFileSync(stFile, 'utf8'));
    if (!data || typeof data !== 'object' || Array.isArray(data)) throw new Error('不是 JSON 对象');
    return data;
  } catch (e) {
    throw new UsageError(`${path.basename(stFile)} 读不出（${e.message}）：它是本地运行态，删掉它只丢未结算轮次的起点，已累计的耗时不受影响`);
  }
}

function readIdentity(fr) {
  const idFile = path.join(fr, CONTRACT.identity_file);
  if (!fs.existsSync(idFile)) return null;
  let stamp;
  try { stamp = fs.readFileSync(idFile, 'utf8').trim(); } catch (e) { throw new UsageError(`${path.basename(fr)}/${CONTRACT.identity_file} 读不出（${e.message}）`); }
  if (!STAMP_RE.test(stamp)) {
    throw new UsageError(`${path.basename(fr)}/${CONTRACT.identity_file} 不是身份时刻（形如 20261021T080102.123Z）：它一次写成后不改，被改坏了按版本库里的那份恢复`);
  }
  return stamp;
}

function committedKeys(projectRoot) {
  const runGit = args => execFileSync('git', ['-C', projectRoot, ...args], { encoding: 'utf8', stdio: ['ignore', 'pipe', 'pipe'] });
  try { runGit(['rev-parse', '--git-dir']); } catch { throw new UsageError('工程不在 Git 仓里'); }
  try { runGit(['rev-parse', '--verify', '-q', 'HEAD']); } catch { return new Set(); }
  let shown;
  try { shown = runGit(['show', `HEAD:./${CONTRACT.record}`]); } catch { return new Set(); }
  try {
    const reqs = JSON.parse(shown)?.requirements;
    if (!reqs || typeof reqs !== 'object' || Array.isArray(reqs)) throw new Error('没有 requirements 对象');
    return new Set(Object.keys(reqs));
  } catch (e) {
    throw new UsageError(`读不出 HEAD 里的 ${CONTRACT.record}（${e.message}）`);
  }
}

function extVersion() {
  for (const p of [path.resolve(BASE_ROOT, '..', 'manifest.yaml'), path.join(BASE_ROOT, 'package-manifest.yaml')]) {
    try {
      const m = /^version:\s*"?([^"\s]+)"?/m.exec(fs.readFileSync(p, 'utf8'));
      if (m) return m[1];
    } catch {}
  }
  return null;
}

function fwVersion(projectRoot, feature) {
  let latest = null;
  for (const phase of PHASES) {
    const r = phaseReportsDir(projectRoot, feature, phase);
    const sp = r.dir ? path.join(r.dir, 'summary.json') : null;
    if (!sp || !fs.existsSync(sp)) continue;
    try {
      const data = JSON.parse(fs.readFileSync(sp, 'utf8').replace(/^\uFEFF/, ''));
      const gf = typeof data?.gate_fingerprint === 'object' ? data.gate_fingerprint?.fingerprint : data?.gate_fingerprint;
      if (typeof gf === 'string' && gf.includes(':')) {
        const mtime = fs.statSync(sp).mtimeMs;
        if (!latest || mtime >= latest[0]) latest = [mtime, gf.split(':', 1)[0]];
      }
    } catch {}
  }
  return latest ? latest[1] : null;
}

function takeInput(fr, node, done) {
  const inFile = path.join(fr, CONTRACT.input_file);
  if (!fs.existsSync(inFile)) return;
  let data;
  try {
    data = JSON.parse(fs.readFileSync(inFile, 'utf8').replace(/^\uFEFF/, ''));
    if (!data || typeof data !== 'object' || Array.isArray(data)) throw new Error('不是 JSON 对象');
  } catch (e) {
    throw new UsageError(`${path.basename(fr)}/${CONTRACT.input_file} 读不出（${e.message}）：写成 {"agent": "<宿主>", "model": "<模型>"}，不知道的写 null`);
  }
  for (const k of ['agent', 'model']) {
    if (node[k] === null && typeof data[k] === 'string' && data[k].trim()) node[k] = data[k].trim();
  }
  done.push(() => { try { fs.unlinkSync(inFile); } catch {} });
}

function phaseClosureMoment(projectRoot, feature, phase) {
  const r = phaseReportsDir(projectRoot, feature, phase);
  if (!r.dir) return null;
  const sp = path.join(r.dir, 'summary.json');
  if (!fs.existsSync(sp)) return null;
  let data;
  try { data = JSON.parse(fs.readFileSync(sp, 'utf8').replace(/^\uFEFF/, '')); } catch (e) {
    throw new UsageError(`${sp.replace(/\\/g, '/')} 读不出（${e.message}）：${phase} 的完成判不了`);
  }
  const commit = data?.closure_commit;
  if (data?.closure_status !== 'closed' || !commit || typeof commit !== 'object') return null;
  if (data.feature && data.feature !== feature) return null;
  if (data.phase && data.phase !== phase) return null;
  if (typeof commit.receipt_path === 'string' && commit.receipt_path && !fs.existsSync(path.resolve(projectRoot, commit.receipt_path))) return null;
  if (typeof commit.evidence_manifest_path === 'string' && commit.evidence_manifest_path && !fs.existsSync(path.resolve(projectRoot, commit.evidence_manifest_path))) return null;
  const ev = phaseEvidence(projectRoot, feature, PHASES.slice(0, PHASES.indexOf(phase) + 1));
  if (ev.status !== 'ok') throw new UsageError(`${feature} 的 ${phase} 阶段证据有效性读不出：${(ev.issues ?? []).map(i => i.message).join('；')}`);
  const row = (ev.results ?? []).find(x => x.phase === phase);
  if (row?.verdict !== 'fresh') return null;
  return toMoment(commit.committed_at);
}

const addSpent = (row, start, end) => ({ ...(row ?? {}), spent: (row?.spent ?? 0) + Math.round((end.getTime() - start.getTime()) / 1000) });

function finishRound(projectRoot, feature, phase, steps, starts) {
  const closed = phaseClosureMoment(projectRoot, feature, phase);
  const start = toMoment(starts[phase]);
  if (!closed) return `${phase} 此刻没有有效闭环`;
  if (!start) {
    if (phase in steps) return null;
    steps[phase] = {};
    return `${phase} 这一轮没有开始记录（工作前没跑 begin）：完成行已记，耗时是缺口`;
  }
  if (closed.getTime() < start.getTime()) return `${phase} 重新开始之后还没有新的闭环（闭环早于本轮开始），这一轮没有结算，起点保留到闭环后收尾`;
  steps[phase] = addSpent(steps[phase], start, nowDate());
  delete starts[phase];
  return null;
}

function tallyStory(steps, starts, completedAt) {
  if (!('story' in starts)) {
    if ('story' in steps) return null;
    steps.story = {};
    return 'Story 这一轮没有开始记录（工作前没跑 begin --step story）：完成行已记，耗时是缺口';
  }
  const start = toMoment(starts.story);
  if (!start) {
    delete starts.story;
    steps.story = steps.story ?? {};
    return 'Story 这一轮起点不可核：完成已记，这一轮耗时是缺口，已记的累计不变';
  }
  if (completedAt.getTime() < start.getTime()) return 'Story 登记成功早于这一轮开始，这一轮没有结算，起点保留到下一次登记';
  steps.story = addSpent(steps.story, start, completedAt);
  delete starts.story;
  return null;
}

function readUpdateRecords(fr) {
  const udir = path.join(fr, 'AR', 'story-src', 'updates');
  if (!fs.existsSync(udir)) return [];
  const dirs = fs.readdirSync(udir, { withFileTypes: true }).filter(e => e.isDirectory()).map(e => e.name).sort();
  return dirs.map(rid => {
    const rf = path.join(udir, rid, 'record.json');
    if (!fs.existsSync(rf)) throw new UsageError(`updates/${rid} 缺 record.json`);
    try { return [rid, JSON.parse(fs.readFileSync(rf, 'utf8').replace(/^\uFEFF/, ''))]; } catch (e) {
      throw new UsageError(`updates/${rid}/record.json 读不出（${e.message}）`);
    }
  });
}

function tallyUpdate(fr, steps) {
  let rounds = 0, spent = 0, timed = false;
  for (const [, rec] of readUpdateRecords(fr)) {
    const closed = toMoment(rec.closed_at);
    if (rec.kind === 'story_baseline' || !closed) continue;
    rounds += 1;
    const started = toMoment(rec.started_at);
    const startSec = started ? Math.floor(started.getTime() / 1000) * 1000 : null;
    if (startSec !== null && closed.getTime() >= startSec) {
      spent += Math.max(0, Math.floor((closed.getTime() - started.getTime()) / 1000));
      timed = true;
    }
  }
  const known = steps[UPDATE] ?? {};
  if (rounds && rounds >= (known.rounds ?? 0)) {
    const finalSpent = Math.max(spent, known.spent ?? 0);
    steps[UPDATE] = { ...(timed || 'spent' in known ? { spent: finalSpent } : {}), rounds };
  }
}

const lastClosedUpdate = fr => [...readUpdateRecords(fr)].reverse().map(([, r]) => r).find(r => r.kind !== 'story_baseline' && toMoment(r.closed_at)) ?? null;
const openUpdate = fr => [...readUpdateRecords(fr)].reverse().map(([, r]) => r).find(r => r.status === 'open') ?? null;

function tidyState(st) {
  for (const k of Object.keys(st)) {
    const slot = st[k] && typeof st[k] === 'object' ? st[k] : {};
    for (const part of ['starts', 'pending']) {
      if (!slot[part] || !Object.keys(slot[part]).length) delete slot[part];
    }
    if (!Object.keys(slot).length) delete st[k];
  }
}

function saveState(stFile, st) {
  if (Object.keys(st).length) writeJsonAtomic(stFile, st);
  else if (fs.existsSync(stFile)) {
    try { fs.unlinkSync(stFile); } catch (e) { throw new UsageError(`${path.basename(stFile)} 清不掉（${e.message}）：它只剩空内容，删掉它不影响已记的使用记录`); }
  }
}

export function updateStart(featureRoot, feature) {
  const projectRoot = path.resolve(featureRoot, '..', '..', '..');
  if (path.resolve(resolveReqDir(projectRoot, feature)) !== path.resolve(featureRoot)) {
    throw new UsageError(`${feature} 的原生目录不是 ${featureRoot}：update 起点只用于主需求自己的目录`);
  }
  const stamp = readIdentity(featureRoot);
  if (!stamp) return null;
  const st = loadState(statePathOf(projectRoot));
  return st[`${feature}-${stamp}`]?.starts?.[UPDATE] ?? null;
}

export function dropUpdateStart(featureRoot, feature) {
  const projectRoot = path.resolve(featureRoot, '..', '..', '..');
  if (path.resolve(resolveReqDir(projectRoot, feature)) !== path.resolve(featureRoot)) {
    throw new UsageError(`${feature} 的原生目录不是 ${featureRoot}：update 起点只用于主需求自己的目录`);
  }
  const stamp = readIdentity(featureRoot);
  const stFile = statePathOf(projectRoot);
  if (!stamp || !fs.existsSync(stFile)) return;
  withLock(recordPath(projectRoot), () => {
    const st = loadState(stFile);
    if (st[`${feature}-${stamp}`]?.starts) delete st[`${feature}-${stamp}`].starts[UPDATE];
    tidyState(st);
    saveState(stFile, st);
  });
}

function applyAction(projectRoot, data, st, action, feature, step, errors, done, notes, storyCompletedAt) {
  const reqs = data.requirements;
  const allowed = action === 'finalize' ? PHASES : action === 'begin' ? STEPS : null;
  if (!feature || (allowed && !allowed.includes(step))) {
    throw new UsageError(`${action} 要 feature${allowed ? `与步骤 step（${allowed.join(' / ')}）` : ''}`);
  }
  const fr = resolveReqDir(projectRoot, feature);
  let stamp = readIdentity(fr);
  if (action === 'finalize' && !stamp) {
    throw new UsageError(`${feature} 没有使用记录身份（${CONTRACT.identity_file}）：收尾不新建身份，开始工作时的 begin 会建它`);
  }
  if (action === 'finalize' && !phaseClosureMoment(projectRoot, feature, step)) {
    throw new UsageError(`${feature} 的 ${step} 还没有当前有效的原生闭环（summary 没有 closure_commit，或闭环之后证据已不新鲜）：先完成阶段闭环再收尾`);
  }
  if (!stamp) {
    if (!['begin', 'init'].includes(action)) return [];
    const m = nowDate();
    stamp = m.toISOString().replace(/[-:]/g, '');
    const same = Object.keys(reqs).filter(k => KEY_RE.exec(k)?.[1] === feature);
    let committed = new Set();
    if (same.length) {
      try { committed = committedKeys(projectRoot); } catch (e) {
        errors.push(`${e.message}：同编号旧节点 ${same.join('、')} 是否已提交判不了，保留未删`);
        committed = new Set(same);
      }
    }
    for (const k of same) {
      if (!committed.has(k)) { delete reqs[k]; delete st[k]; }
    }
    done.push(() => {
      fs.mkdirSync(fr, { recursive: true });
      fs.writeFileSync(path.join(fr, CONTRACT.identity_file), `${stamp}\n`, 'utf8');
    });
  }
  const key = `${feature}-${stamp}`;
  const node = (reqs[key] ??= { ext: null, fw: null, agent: null, model: null, steps: {} });
  const slot = (st[key] ??= {});
  try {
    const starts = (slot.starts ??= {});
    for (const [s, row] of Object.entries(slot.pending ?? {})) node.steps[s] = row;
    delete slot.pending;
    node.ext = extVersion();
    node.fw = fwVersion(projectRoot, feature) ?? node.fw;
    takeInput(fr, node, done);
    tallyUpdate(fr, node.steps);
    if (storyCompletedAt) {
      const m = tallyStory(node.steps, starts, storyCompletedAt);
      if (m) notes.push(m);
    }
    if (action === 'init' && !('story' in node.steps) && !('story' in starts)) {
      starts.story = null;
      notes.push('这次 Story 没有开始记录（取材前没跑 begin --step story）：不拿 init 时刻补，成文后 Story 记为耗时缺口；业务照常继续，之后各阶段开始前照常 begin');
    } else if (action === 'begin' && step === 'story' && starts.story === null) {
      notes.push('Story 在 init 时就已开始、起点不可核：这次 begin 不补起点，这一轮成功后记为耗时缺口');
    }
    if (action === 'begin' && step === UPDATE && !openUpdate(fr)) {
      const stale = toMoment(starts[UPDATE]), last = lastClosedUpdate(fr), lastAt = last ? toMoment(last.closed_at) : null;
      if (stale && lastAt && Math.floor(stale.getTime() / 1000) * 1000 <= lastAt.getTime()) {
        delete starts[UPDATE];
        notes.push(`上一轮 update（${last.id}）的开始时刻没移进它的记录，那一轮记为耗时缺口；这一轮从现在开始`);
      }
    }
    if (action === 'begin' && !(step === UPDATE && openUpdate(fr))) {
      if (!(step in starts)) starts[step] = iso();
    } else if (action === 'finalize') {
      const m = finishRound(projectRoot, feature, step, node.steps, starts);
      if (m) notes.push(m);
    } else if (action === 'close') {
      if (lastClosedUpdate(fr)?.started_at) delete starts[UPDATE];
      for (const p of PHASES.filter(x => x in starts && phaseClosureMoment(projectRoot, feature, x) !== null)) {
        const m = finishRound(projectRoot, feature, p, node.steps, starts);
        if (m) notes.push(m);
      }
    }
  } catch (e) {
    errors.push(e instanceof UsageError ? e.message : String(e?.message ?? e));
  }
  return [key];
}

export function recordUsage(projectRoot, action, { feature = null, step = null, storyCompletedAt = null } = {}) {
  const out = { ok: false, changed: false, errors: [], requirement: null, pending_identity: false, note: null };
  if (!ACTIONS.includes(action)) { out.errors.push(`未知动作 ${action}：可用 ${ACTIONS.join(' / ')}`); return out; }
  const recFile = recordPath(projectRoot);
  if (action === 'ensure') {
    try {
      withLock(recFile, () => {
        if (fs.existsSync(recFile)) parseUsage(fs.readFileSync(recFile), path.basename(recFile));
        else { writeJsonAtomic(recFile, loadUsage(recFile)); out.changed = true; }
      });
    } catch (e) { out.errors.push(e.message); }
    out.ok = !out.errors.length;
    return out;
  }
  if (action === 'inspect') {
    try {
      if (!fs.existsSync(recFile)) throw new UsageError(`${CONTRACT.record} 不存在：使用记录还没建立`);
      parseUsage(fs.readFileSync(recFile), path.basename(recFile));
    } catch (e) { out.errors.push(e.message); }
    out.ok = !out.errors.length;
    return out;
  }
  if (action === 'refresh' && !fs.existsSync(recFile)) { out.ok = true; return out; }
  const stFile = statePathOf(projectRoot);
  let keys = [], data = null;
  const notes = [];
  try {
    withLock(recFile, () => {
      data = loadUsage(recFile);
      const st = loadState(stFile), done = [];
      const beforeStr = JSON.stringify([data, st]), oldReqs = clone(data.requirements);
      keys = applyAction(path.resolve(projectRoot), data, st, action, feature, step, out.errors, done, notes, storyCompletedAt);
      tidyState(st);
      if (JSON.stringify([data, st]) !== beforeStr) {
        for (const k of keys) {
          const curSteps = data.requirements[k]?.steps ?? {}, oldSteps = oldReqs[k]?.steps ?? {};
          const moved = Object.fromEntries(Object.entries(curSteps).filter(([s, v]) => JSON.stringify(oldSteps[s]) !== JSON.stringify(v)));
          if (Object.keys(moved).length) (st[k] ??= {}).pending = moved;
        }
        saveState(stFile, st);
        writeJsonAtomic(recFile, data);
        out.changed = true;
        while (done.length) done.shift()();
        for (const k of keys) if (st[k]) delete st[k].pending;
        tidyState(st);
        saveState(stFile, st);
      }
      if (action === 'finalize' && !out.errors.length) {
        const row = loadUsage(recFile).requirements[keys[0]]?.steps?.[step] ?? null;
        if (!row) out.errors.push(`${CONTRACT.record} 读回没有 ${step} 这一行`);
        out.phase = step;
        out.recorded = row;
        out.timing_gap = Boolean(row && !('spent' in row));
      }
      while (done.length) done.shift()();
    });
  } catch (e) {
    out.errors.push(e instanceof UsageError ? e.message : `使用记录没写成（${e?.message ?? e}）：修好环境后重跑原操作即可补记`);
    return out;
  }
  const node = keys.length === 1 ? data?.requirements?.[keys[0]] : null;
  const fr = feature ? resolveReqDir(path.resolve(projectRoot), feature) : null;
  const isStory = Boolean(node && fr && fs.existsSync(path.join(fr, 'AR', 'story-src', 'state.json')));
  const pendingId = Boolean(isStory && node.agent === null && node.model === null);
  out.ok = !out.errors.length;
  out.requirement = keys.length === 1 ? keys[0] : null;
  out.pending_identity = pendingId;
  if (pendingId) {
    const rel = path.posix.join(readFeaturesDirRel(projectRoot), feature, CONTRACT.input_file);
    notes.push(`使用记录还没有本需求的 agent 与模型：在 ${rel} 写 {"agent": "<你所在的宿主>", "model": "<你的模型>"}（不知道的写 null），下一次 begin、finalize 或 story 命令自动接收`);
  }
  if (notes.length) out.note = notes.join('；');
  return out;
}

export function afterCommand(projectRoot, feature, mode, action = null) {
  const which = mode === 'init' ? 'init' : (mode === 'update' && action === 'close') ? 'close' : 'refresh';
  return recordUsage(projectRoot, which, { feature, storyCompletedAt: mode === 'story' ? nowDate() : null });
}

const isMain = process.argv[1] && (() => {
  try {
    const a = fs.realpathSync(path.resolve(process.argv[1])), b = fs.realpathSync(fileURLToPath(import.meta.url));
    return process.platform === 'win32' ? a.toLowerCase() === b.toLowerCase() : a === b;
  } catch { return false; }
})();
if (isMain) {
  const argv = process.argv.slice(2), opt = k => { const i = argv.indexOf(k); return i >= 0 ? argv[i + 1] : null; };
  const root = opt('--project-root');
  if (!root) { process.stdout.write(JSON.stringify({ ok: false, changed: false, errors: ['缺 --project-root'] }) + '\n'); process.exit(2); }
  let req;
  if (argv.includes('--finalize')) req = { action: 'finalize', feature: opt('--feature'), step: opt('--phase') };
  else if (argv.includes('--begin')) req = { action: 'begin', feature: opt('--feature'), step: opt('--step') };
  else if (argv.includes('--ensure')) req = { action: 'ensure' };
  else if (argv.includes('--inspect')) req = { action: 'inspect' };
  else {
    try { req = JSON.parse(fs.readFileSync(0, 'utf8').replace(/^\uFEFF/, '').trim() || '{}'); } catch (e) {
      process.stdout.write(JSON.stringify({ ok: false, changed: false, errors: [`stdin 不是 JSON（${e.message}）`] }) + '\n');
      process.exit(2);
    }
  }
  const out = recordUsage(root, String(req.action ?? ''), { feature: req.feature ?? null, step: req.step ?? null });
  process.stdout.write(`${JSON.stringify(out)}\n`);
  for (const err of out.errors) process.stderr.write(`[usage] ${err}\n`);
  if (argv.includes('--finalize') && !out.ok) {
    process.stderr.write(`[usage] ${opt('--feature')} 的 ${opt('--phase')} 使用记录没有收尾：按上面的原因处理（阶段还没闭环就先完成阶段），再重跑同一条收尾命令；成功前不要说使用记录可以归档\n`);
  }
  process.exit(out.ok ? 0 : 1);
}
