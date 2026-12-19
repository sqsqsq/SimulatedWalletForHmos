#!/usr/bin/env node
import * as fs from 'node:fs';
import * as path from 'node:path';
import { execFileSync } from 'node:child_process';
import { fileURLToPath } from 'node:url';
const HERE = path.dirname(fileURLToPath(import.meta.url));
const BASE_ROOT = path.resolve(HERE, '..', '..', '..', '..');
const CONTRACT = JSON.parse(fs.readFileSync(path.join(BASE_ROOT, 'skills', 'story', 'contracts', 'usage.json'), 'utf8'));
const SCHEMA = CONTRACT.schema;
export const STEPS = CONTRACT.steps;
const UPDATE = 'story update';
const NODE_FIELDS = ['ext', 'fw', 'agent', 'model', 'steps'];
const STAMP_RE = /^\d{8}T\d{6}\.\d{3}Z$/;
const KEY_RE = /^(.+)-(\d{8}T\d{6}\.\d{3}Z)$/;
const OLD_MSG = '旧合同的使用记录（编号直作键，或含 name/version/features、start/verdict/completed/last_result）：'
  + '本版不支持，也不自动转换——旧版进行中的需求在旧版收口，或从 init 重起；原文件不改写';
const LOCK_WAIT_MS = Number(process.env.USAGE_LOCK_WAIT_MS || 10000);
const SLEEP_BUF = new Int32Array(new SharedArrayBuffer(4));
const sleepMs = ms => Atomics.wait(SLEEP_BUF, 0, 0, ms);
const clone = v => JSON.parse(JSON.stringify(v));

const nowDate = () => (process.env.USAGE_NOW_ISO ? new Date(process.env.USAGE_NOW_ISO) : new Date());
const iso = (d = nowDate()) => d.toISOString();
const toMoment = v => {
  if (typeof v !== 'string' || !v.trim()) return null;
  if (!/(?:Z|[+-]\d{2}:\d{2})$/i.test(v.trim())) return null;
  const ms = Date.parse(v);
  return Number.isNaN(ms) ? null : new Date(ms);
};

export class UsageError extends Error {}
const recordPath = projectRoot => path.join(projectRoot, ...CONTRACT.record.split('/'));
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

function writeJsonAtomic(filePath, data) {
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

function snapshot(recFile) {
  if (!fs.existsSync(recFile)) return { raw: Buffer.alloc(0), data: { schema: SCHEMA, requirements: {} } };
  let raw;
  try { raw = fs.readFileSync(recFile); } catch (e) { throw new UsageError(`${path.basename(recFile)} 读不出（${e.message}）`); }
  return { raw, data: parseUsage(raw, path.basename(recFile)) };
}
const loadUsage = recFile => snapshot(recFile).data;

export function recordUsage(projectRoot, action) {
  const out = { ok: false, changed: false, errors: [], requirement: null, pending_identity: false, note: null };
  if (!['ensure', 'inspect'].includes(action)) { out.errors.push(`未知动作 ${action}：可用 ensure / inspect`); return out; }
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
}

if (process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  const args = process.argv.slice(2);
  const root = args.indexOf('--project-root');
  const out = root >= 0 && args[root + 1]
    ? recordUsage(args[root + 1], args.includes('--ensure') ? 'ensure' : 'inspect')
    : {ok:false, errors:['缺 --project-root']};
  console.log(JSON.stringify(out));
  if (!out.ok) process.exitCode = 1;
}
