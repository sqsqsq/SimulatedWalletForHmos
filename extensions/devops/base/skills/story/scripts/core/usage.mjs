#!/usr/bin/env node
import * as fs from 'node:fs';
import * as path from 'node:path';
import { fileURLToPath } from 'node:url';
import { resolveAuthorizedPath, canonicalJson, sha256Hex, resolveProjectPaths } from '../../../../hooks/shared/paths.mjs';
import { parseYaml } from '../../../../hooks/shared/yaml.mjs';
import {
  readManagedRunState,
  findManagedDesignRequests,
  readBlueprint,
} from '../../../../hooks/shared/framework-access.mjs';
import { updateRecord } from './update.mjs';

const HERE = path.dirname(fileURLToPath(import.meta.url));
const BASE_ROOT = path.resolve(HERE, '..', '..', '..', '..');
const CONTRACT = JSON.parse(fs.readFileSync(path.join(BASE_ROOT, 'skills', 'story', 'contracts', 'usage.json'), 'utf8'));
const SCHEMA = CONTRACT.schema;
const STEPS = CONTRACT.steps;
const UPDATE = 'story update';
const NODE_FIELDS = ['ext', 'fw', 'agent', 'model', 'steps'];
const STAMP_RE = /^\d{8}T\d{6}\.\d{3}Z$/;
const KEY_RE = /^(.+)-(\d{8}T\d{6}\.\d{3}Z)$/;
const OLD_MSG = '旧合同的使用记录（编号直作键，或含 name/version/features、start/verdict/completed/last_result）：'
  + '本版不支持，也不自动转换——旧版进行中的需求在旧版收口，或从 init 重起；原文件不改写';
const LOCK_WAIT_MS = Number(process.env.USAGE_LOCK_WAIT_MS || 10000);
const SLEEP_BUF = new Int32Array(new SharedArrayBuffer(4));
const sleepMs = ms => Atomics.wait(SLEEP_BUF, 0, 0, ms);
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
    if (fs.existsSync(lock)) {
      const st = fs.statSync(lock);
      if (st.isDirectory() || !(st.mode & 0o200)) {
        throw new UsageError(`${path.basename(lock)} 打不开（只读权限或被目录占用）`);
      }
    }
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

/**
 * 独立读取 Extension manifest.yaml（YAML）与 Framework package.json（JSON）版本，
 * 刻意损坏其中一件时不清空另一件的身份，分别上报缺口。
 */
export function readEnvironmentVersions(projectRoot, actor = null) {
  const clean = value => (typeof value === 'string' && value.trim() ? value.trim() : null);
  const gaps = [];
  let ext = null;
  try {
    const extFile = path.resolve(BASE_ROOT, '..', 'manifest.yaml');
    const parsed = parseYaml(fs.readFileSync(extFile, 'utf8'), { projectRoot });
    ext = clean(parsed?.version);
    if (!ext) gaps.push('Extension 缺版本');
  } catch (error) {
    gaps.push(`Extension 版本未取得 ${error.message}`);
  }
  let fw = null;
  try {
    const fwFile = path.join(projectRoot, 'framework', 'package.json');
    const parsed = JSON.parse(fs.readFileSync(fwFile, 'utf8'));
    fw = clean(parsed?.version);
    if (!fw) gaps.push('Framework 缺版本');
  } catch (error) {
    gaps.push(`Framework 版本未取得 ${error.message}`);
  }
  return { agent: clean(actor?.agent), model: clean(actor?.model), ext, fw, gaps };
}

export function usageLedger(projectRoot, action) {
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

// 账本只保存最后一次活动身份。锁内沿同单已结算原件比较完成时刻，不按收账顺序覆盖。
function settledUpdates(request, record, key, rounds) {
  if (!rounds) return [];
  const folder = path.join(request.srcDir, 'updates');
  if (!fs.existsSync(folder)) return [];
  const settled = [];
  for (const item of fs.readdirSync(folder, { withFileTypes: true })) {
    if (!item.isDirectory() || item.name === record.update_id) continue;
    const other = updateRecord(request, item.name).record;
    if (other?.usage?.key !== key || !other.usage.recorded || other.usage.after.rounds > rounds) continue;
    const end = toMoment(other.closed_at);
    if (!end) throw new UsageError('已入账原轮缺完成时间 ' + item.name);
    settled.push({ end, round: other.usage.after.rounds });
  }
  return settled;
}

// 唯一账本写入者：处理独立更新关闭（story update）与受管/直接活动结算（finalize）。
export function recordUsage(request, activity, outcome) {
  if (activity === 'finalize') {
    return recordFinalizedActivities(outcome);
  }
  if (activity !== UPDATE) throw new UsageError('当前无此活动的获权结算入口 ' + activity);
  if (outcome?.feature !== request.feature || outcome.status !== 'closed' || !outcome.update_id) {
    throw new UsageError('缺本次独立更新的完成事实');
  }
  const file = resolveAuthorizedPath(request.root, [request.root], recordPath(request.root));
  return withLock(file, () => {
    const { file: original, record } = updateRecord(request, outcome.update_id);
    if (!record || record.status !== 'closed' || record.closed_at !== outcome.closed_at || record.pending?.length) {
      throw new UsageError('本单原件未完成或已换版');
    }
    const start = toMoment(record.started_at), end = toMoment(record.closed_at);
    if (!start || !end || end < start) throw new UsageError('缺有效起止时间，未猜测耗时');
    const { data } = snapshot(file);
    const identity = resolveAuthorizedPath(request.root, [request.featureRoot], path.join(request.featureRoot, CONTRACT.identity_file));
    if (!fs.existsSync(identity)) {
      if (record.usage) throw new UsageError('原结算身份遗失，请按原记录恢复');
      fs.writeFileSync(identity, start.toISOString().replace(/[-:]/g, '') + '\n', { flag: 'wx' });
    }
    const stamp = fs.readFileSync(identity, 'utf8').trim();
    if (!STAMP_RE.test(stamp)) throw new UsageError('本单 .usage-id 损坏，请恢复原始身份');
    const key = request.feature + '-' + stamp;
    const node = data.requirements[key] ??= { ext: null, fw: null, agent: null, model: null, steps: {} };
    const prior = node.steps[UPDATE] ?? {};
    const { ext = null, fw = null, agent = null, model = null, gaps = [] } = record.completed_by ?? {};
    const warnings = [...gaps];
    if (!agent || !model) warnings.push('本次执行者或模型未获确证');
    if (!record.completed_by) warnings.push('原完成记录没有版本依据，不能从补记环境推断');
    const elapsed = Math.round((end - start) / 1000);
    if (!elapsed) warnings.push('本轮耗时不足可记精度');
    const result = { recorded: true, changed: false, key, warnings, timing: '本轮起止间的经过时间，含等待和中断' };
    if (record.usage && record.usage.key !== key) throw new UsageError('与本次已记录身份不符');
    if (record.usage?.recorded) {
      if (prior.rounds > record.usage.after.rounds || canonicalJson(prior) === canonicalJson(record.usage.after)) return result;
      throw new UsageError('账本与已确认的原轮记录不符，保留现场，请核原账');
    }
    const settled = settledUpdates(request, record, key, prior.rounds);
    if (record.usage && !settled.some(other => other.round === record.usage.after.rounds)) {
      if (canonicalJson(prior) === canonicalJson(record.usage.after)) {
        record.usage.recorded = true;
        writeJsonAtomic(original, record);
        return result;
      }
      if (canonicalJson(prior) !== canonicalJson(record.usage.before)) throw new UsageError('原账与交回时不一致，保留现场');
    }
    const after = { ...prior, rounds: (prior.rounds ?? 0) + 1 };
    if (elapsed > 0) after.spent = (prior.spent ?? 0) + elapsed;
    record.usage = { key, before: prior, after };
    writeJsonAtomic(original, record);
    node.steps[UPDATE] = after;
    if (!settled.some(other => other.end >= end)) Object.assign(node, { ext, fw, agent, model });
    parseUsage(Buffer.from(JSON.stringify(data)), file);
    writeJsonAtomic(file, data);
    if (canonicalJson(loadUsage(file)) !== canonicalJson(data)) throw new UsageError('账本替换后读回不一致');
    record.usage.recorded = true;
    writeJsonAtomic(original, record);
    return { ...result, changed: true };
  });
}

// ─── 受管运行、直接交稿与主会话直改的当次结算 ────────────────────────────────────────────

function checkCandidateConflict(projectRoot, candidatePaths = []) {
  const root = path.resolve(projectRoot);
  const ledgerAbs = path.resolve(recordPath(root));
  const ledgerRel = path.relative(root, ledgerAbs).split(path.sep).join('/');
  for (const raw of candidatePaths ?? []) {
    if (typeof raw !== 'string' || !raw.trim()) continue;
    const trimmed = raw.trim().replace(/\\/g, '/').replace(/^\.\//, '');
    if (!trimmed || trimmed === '.') continue;
    const abs = path.isAbsolute(raw) ? path.resolve(raw) : path.resolve(root, trimmed);
    if (abs === ledgerAbs) {
      return `候选被验输入包含账本 ${ledgerRel}：写前停写并报告漏记范围，不得无条件排除账本`;
    }
    if (fs.existsSync(abs) && fs.statSync(abs).isDirectory() && abs !== root && ledgerAbs.startsWith(abs + path.sep)) {
      return `候选被验目录 ${trimmed} 覆盖账本 ${ledgerRel}：写前停写并报告漏记范围`;
    }
  }
  return null;
}

/**
 * 从单次运行自己的权威事件中索引配对的调用与工具时间区间。
 * 仅用于为已由正式对象采信的活动查找耗时，绝不把调用结束事件本身当成工作完成。
 */
function indexRunTimings(events = []) {
  const invokeStarts = new Map();
  const invokeEnds = new Map();
  const harnessStarts = new Map();
  const harnessEnds = new Map();
  const parentIntervals = [];

  for (const ev of events ?? []) {
    if (!ev || typeof ev !== 'object') continue;
    const type = String(ev.type ?? ev.event ?? '').trim();
    const invokeId = String(ev.invoke_id ?? ev.invokeId ?? '').trim();
    const ts = toMoment(ev.ts ?? ev.timestamp ?? ev.at);
    if (!invokeId) continue;
    const phase = String(ev.phase ?? ev.role ?? ev.agent_role ?? '').trim().toLowerCase();
    if (type === 'agent_invoke_start') {
      if (!invokeStarts.has(invokeId)) invokeStarts.set(invokeId, { ts, phase });
    } else if (type === 'agent_invoke_end') {
      const start = invokeStarts.get(invokeId);
      const effPhase = phase || start?.phase || '';
      invokeEnds.set(invokeId, {
        ts,
        phase: effPhase,
        ok: ev.ok !== false && !['failed', 'error', 'waiting', 'rejected'].includes(String(ev.status ?? '').toLowerCase()),
      });
      if (start?.ts && ts && ts >= start.ts) {
        parentIntervals.push({ startMs: start.ts.getTime(), endMs: ts.getTime(), invokeId, phase: effPhase });
      }
    } else if (type === 'harness_start') {
      if (!harnessStarts.has(invokeId)) harnessStarts.set(invokeId, { ts, operation: ev.operation ?? ev.work_unit_evidence_tool ?? null });
    } else if (type === 'harness_end') {
      harnessEnds.set(invokeId, {
        ts,
        operation: ev.operation ?? ev.work_unit_tool_result?.operation ?? harnessStarts.get(invokeId)?.operation ?? null,
      });
    }
  }

  return { invokeStarts, invokeEnds, harnessStarts, harnessEnds, parentIntervals };
}

function invokeTiming(indexed, invokeId) {
  const start = indexed.invokeStarts.get(invokeId);
  const end = indexed.invokeEnds.get(invokeId);
  if (start?.ts && end?.ts && end.ts >= start.ts) {
    return { spent: Math.round((end.ts - start.ts) / 1000), completed_at: end.ts.toISOString(), timing_gap: null };
  }
  return { spent: null, completed_at: end?.ts?.toISOString() ?? null, timing_gap: `调用 ${invokeId} 缺有效起止事件，保留完成行而不猜测或填零` };
}

function subtractIntervals(startMs, endMs, masks = []) {
  let segs = [[startMs, endMs]];
  for (const m of masks) {
    if (!m || m.endMs <= m.startMs) continue;
    const next = [];
    for (const [a, b] of segs) {
      if (m.endMs <= a || m.startMs >= b) { next.push([a, b]); continue; }
      if (m.startMs > a) next.push([a, m.startMs]);
      if (m.endMs < b) next.push([m.endMs, b]);
    }
    segs = next;
    if (!segs.length) break;
  }
  return segs.reduce((sum, [a, b]) => sum + (b - a), 0);
}

function toolTiming(indexed, invokeId, operation) {
  const start = indexed.harnessStarts.get(invokeId);
  const end = indexed.harnessEnds.get(invokeId);
  if (!start?.ts || !end?.ts || end.ts < start.ts) {
    return {
      spent: null,
      completed_at: end?.ts?.toISOString() ?? null,
      timing_gap: `${operation} 工具调用 ${invokeId} 缺独立起止边界，保留完成行而不填零`,
    };
  }
  const sMs = start.ts.getTime();
  const eMs = end.ts.getTime();
  const nonOverlapMs = subtractIntervals(sMs, eMs, indexed.parentIntervals);
  if (nonOverlapMs <= 0 && eMs > sMs) {
    return {
      spent: null,
      completed_at: end.ts.toISOString(),
      timing_gap: `${operation} 工具调用 ${invokeId} 区间完全落在父调用内，去重后不重复计入独立耗时`,
    };
  }
  return {
    spent: Math.round(nonOverlapMs / 1000),
    completed_at: end.ts.toISOString(),
    timing_gap: null,
  };
}

function readPendingMarker(pendingPath, legacyJournalPath = null) {
  const confirmed = new Set();
  let key = null;
  let lastCompletedAt = null;
  let pending = null;

  // 只读兼容旧版记录中的已确认活动键，不删除旧文件，也不继续写第二套耗时账本
  if (legacyJournalPath && fs.existsSync(legacyJournalPath)) {
    try {
      const oldDoc = JSON.parse(fs.readFileSync(legacyJournalPath, 'utf8'));
      if (oldDoc && typeof oldDoc === 'object' && oldDoc.schema === 1) {
        if (typeof oldDoc.key === 'string') key = oldDoc.key;
        if (oldDoc.settled && typeof oldDoc.settled === 'object') {
          for (const id of Object.keys(oldDoc.settled)) confirmed.add(id);
        }
      }
    } catch {}
  }

  if (!fs.existsSync(pendingPath)) {
    return { schema: 1, key, confirmed_ids: [...confirmed], last_completed_at: lastCompletedAt, pending };
  }
  let doc;
  try {
    doc = JSON.parse(fs.readFileSync(pendingPath, 'utf8'));
  } catch {
    throw new UsageError(`待写恢复记录损坏：${pendingPath}，请先核实原件`);
  }
  if (!doc || typeof doc !== 'object' || doc.schema !== 1 || !Array.isArray(doc.confirmed_ids)) {
    throw new UsageError(`待写恢复记录格式不合合同：${pendingPath}，请先核实原件`);
  }
  for (const id of doc.confirmed_ids) if (typeof id === 'string') confirmed.add(id);
  return {
    schema: 1,
    key: doc.key ?? key,
    confirmed_ids: [...confirmed],
    last_completed_at: doc.last_completed_at ?? lastCompletedAt,
    pending: doc.pending ?? null,
  };
}

function recordFinalizedActivities(outcome) {
  if (!outcome || typeof outcome !== 'object' || !outcome.projectRoot || !outcome.feature || !outcome.identityDir || !outcome.pendingPath) {
    throw new UsageError('结算输入缺少项目根、原主体或待写位置');
  }
  const {
    projectRoot,
    feature,
    identityDir,
    pendingPath,
    legacyJournalPath = null,
    activities = [],
    actor = null,
    stampAnchor = null,
    candidatePaths = [],
    scopeCovered = false,
  } = outcome;

  const conflict = checkCandidateConflict(projectRoot, candidatePaths);
  if (conflict) {
    return { ok: false, recorded: false, changed: false, reason: 'candidate_conflict', message: conflict };
  }

  const file = resolveAuthorizedPath(projectRoot, [projectRoot], recordPath(projectRoot));
  return withLock(file, () => {
    const marker = readPendingMarker(pendingPath, legacyJournalPath);
    const { data } = snapshot(file);
    fs.mkdirSync(identityDir, { recursive: true });
    const identity = resolveAuthorizedPath(projectRoot, [projectRoot], path.join(identityDir, CONTRACT.identity_file));
    if (!fs.existsSync(identity)) {
      if (marker.key) throw new UsageError('原结算身份 .usage-id 遗失，请按原记录恢复');
      const anchor = toMoment(stampAnchor) ?? new Date();
      fs.writeFileSync(identity, anchor.toISOString().replace(/[-:]/g, '') + '\n', { flag: 'wx' });
    }
    const stamp = fs.readFileSync(identity, 'utf8').trim();
    if (!STAMP_RE.test(stamp)) throw new UsageError('本单 .usage-id 损坏，请恢复原始身份');
    const key = `${feature}-${stamp}`;
    if (marker.key && marker.key !== key) throw new UsageError('与本单已结算身份不符');
    marker.key = key;

    const warnings = [];
    const timingGaps = [];
    const confirmedSet = new Set(marker.confirmed_ids);

    // 1) 若存在写后确认中断的 pending，按目标值 / 写前值 / 第三值收口
    if (marker.pending) {
      const curNode = data.requirements[key] ?? null;
      if (curNode && canonicalJson(curNode.steps) === canonicalJson(marker.pending.after_steps)) {
        for (const id of marker.pending.new_ids ?? []) confirmedSet.add(id);
        marker.confirmed_ids = [...confirmedSet];
        if (marker.pending.completed_at) {
          const prev = toMoment(marker.last_completed_at);
          const next = toMoment(marker.pending.completed_at);
          if (next && (!prev || next >= prev)) marker.last_completed_at = marker.pending.completed_at;
        }
        marker.pending = null;
        writeJsonAtomic(pendingPath, marker);
      } else if ((!curNode && !marker.pending.had_node)
        || (curNode && canonicalJson(curNode.steps) === canonicalJson(marker.pending.before_steps))) {
        marker.pending = null;
        writeJsonAtomic(pendingPath, marker);
      } else {
        throw new UsageError('账本在写后恢复前出现第三值，保留现场，请核原账');
      }
    }

    // 2) 去重筛选本次新增活动（不改写 story update）
    const seenInBatch = new Set();
    const added = [];
    const reused = [];
    for (const act of activities) {
      if (!act || !STEPS.includes(act.step) || act.step === UPDATE) continue;
      if (seenInBatch.has(act.id)) continue;
      seenInBatch.add(act.id);
      if (confirmedSet.has(act.id)) {
        reused.push({ id: act.id, step: act.step });
        continue;
      }
      if (act.timing_gap) timingGaps.push(act.timing_gap);
      added.push(act);
    }

    if (!added.length) {
      return {
        ok: true,
        recorded: true,
        changed: false,
        key,
        added: [],
        reused,
        timing_gaps: timingGaps,
        warnings,
      };
    }

    const hadNode = Object.hasOwn(data.requirements, key);
    const node = data.requirements[key] ??= { ext: null, fw: null, agent: null, model: null, steps: {} };
    const beforeSteps = JSON.parse(JSON.stringify(node.steps));

    // 按步骤合并新增活动；若全单扫描遇账本中已有旧值且无先前确认边界，保旧值并报边界缺口，不盲目相加
    const boundaryGaps = [];
    const stepBuckets = new Map();
    for (const act of added) {
      if (!stepBuckets.has(act.step)) stepBuckets.set(act.step, []);
      stepBuckets.get(act.step).push(act);
    }
    const applied = [];
    for (const [step, list] of stepBuckets.entries()) {
      const prior = node.steps[step];
      const hasPrior = prior && typeof prior === 'object';
      if (scopeCovered && hasPrior && confirmedSet.size === 0) {
        boundaryGaps.push(`${step} 账本已有先前记录且缺少增量确认边界，保留既有数值而不重复相加`);
        continue;
      }
      const next = hasPrior ? { ...prior } : {};
      for (const act of list) {
        if (Number.isInteger(act.spent) && act.spent >= 0) {
          next.spent = (next.spent ?? 0) + act.spent;
        }
        applied.push(act);
      }
      node.steps[step] = next;
    }

    if (boundaryGaps.length) warnings.push(...boundaryGaps);
    if (!applied.length) {
      return {
        ok: true,
        recorded: true,
        changed: false,
        key,
        added: [],
        reused,
        timing_gaps: timingGaps,
        warnings,
      };
    }

    // 仅在本次活动完成时刻不早于已知记录且有非空值时更新节点身份，旧轮补记或空值绝不冲掉较新已知值
    const batchMoments = applied.map(a => toMoment(a.completed_at)).filter(Boolean);
    const latestBatchMoment = batchMoments.length
      ? new Date(Math.max(...batchMoments.map(d => d.getTime())))
      : null;
    const latestBatchIso = latestBatchMoment ? latestBatchMoment.toISOString() : null;
    const prevMoment = toMoment(marker.last_completed_at);
    const isOlderBackfill = Boolean(latestBatchMoment && prevMoment && latestBatchMoment < prevMoment);

    const envInfo = readEnvironmentVersions(projectRoot, actor);
    warnings.push(...envInfo.gaps);
    if (!envInfo.agent || !envInfo.model) warnings.push('本次执行者或模型未获确证');
    if (!isOlderBackfill) {
      if (envInfo.ext) node.ext = envInfo.ext;
      if (envInfo.fw) node.fw = envInfo.fw;
      if (envInfo.agent) node.agent = envInfo.agent;
      if (envInfo.model) node.model = envInfo.model;
    } else {
      if (!node.ext && envInfo.ext) node.ext = envInfo.ext;
      if (!node.fw && envInfo.fw) node.fw = envInfo.fw;
      if (!node.agent && envInfo.agent) node.agent = envInfo.agent;
      if (!node.model && envInfo.model) node.model = envInfo.model;
    }

    const afterSteps = JSON.parse(JSON.stringify(node.steps));
    marker.pending = {
      had_node: hadNode,
      before_steps: beforeSteps,
      after_steps: afterSteps,
      new_ids: applied.map(a => a.id),
      completed_at: latestBatchIso,
    };
    writeJsonAtomic(pendingPath, marker);

    parseUsage(Buffer.from(JSON.stringify(data)), file);
    writeJsonAtomic(file, data);
    if (canonicalJson(loadUsage(file)) !== canonicalJson(data)) {
      throw new UsageError('账本替换后读回不一致');
    }

    for (const act of applied) confirmedSet.add(act.id);
    marker.confirmed_ids = [...confirmedSet];
    if (latestBatchMoment && (!prevMoment || latestBatchMoment >= prevMoment)) {
      marker.last_completed_at = latestBatchIso;
    }
    marker.pending = null;
    writeJsonAtomic(pendingPath, marker);

    return {
      ok: true,
      recorded: true,
      changed: true,
      key,
      added: applied.map(a => ({ id: a.id, step: a.step, ...(Number.isInteger(a.spent) ? { spent: a.spent } : {}) })),
      reused,
      timing_gaps: timingGaps,
      warnings,
      steps: afterSteps,
    };
  });
}

function collectRunAcceptedActivities(run, { isParent = false, parentState = null } = {}) {
  const activities = [];
  const indexed = indexRunTimings(run.events ?? []);

  if (isParent && parentState) {
    // 1) design：仅当正式设计实际被采信（短设计核验收绑定 / 完整设计核准入），微型无设计不记
    if (parentState.design_accepted === true && parentState.design_kind !== 'none') {
      const designInvokes = [...indexed.invokeEnds.entries()]
        .filter(([, end]) => end.ok && ['initial-design-author', 'component-design'].includes(end.phase));
      if (designInvokes.length) {
        for (const [invId] of designInvokes) {
          const t = invokeTiming(indexed, invId);
          activities.push({ id: `invoke:${run.run_id}:${invId}`, step: 'design', ...t });
        }
      } else {
        activities.push({
          id: `design:${parentState.feature}:${run.run_id}`,
          step: 'design',
          spent: null,
          completed_at: run.run_end?.ts ?? null,
          timing_gap: `正式设计（${run.run_id}）缺配对 initial-design-author 事件，保留 design 完成行而不填零`,
        });
      }
      // 独立设计质询（仅在正式设计已接收且有成功配对的 design-challenger 时计 review）
      const challengerInvokes = [...indexed.invokeEnds.entries()]
        .filter(([, end]) => end.ok && end.phase === 'design-challenger');
      for (const [invId] of challengerInvokes) {
        const t = invokeTiming(indexed, invId);
        activities.push({ id: `invoke:${run.run_id}:${invId}`, step: 'review', ...t });
      }
    }

    // 2) story / review（设计出版）：仅当原生确认完成且有已接收草稿（needs_owner 半稿不入账）
    const pubDetail = parentState.publication_detail;
    const pubDoc = pubDetail?.publication_doc;
    if (pubDetail?.completion?.required && pubDetail?.completion?.complete && pubDoc?.draft?.document?.sha256
      && pubDoc.draft.status !== 'needs_owner') {
      const authorInv = pubDoc.draft.author_invocation || `draft:${pubDoc.draft.document.sha256}`;
      const authorT = indexed.invokeEnds.has(authorInv)
        ? invokeTiming(indexed, authorInv)
        : { spent: null, completed_at: null, timing_gap: `成文调用 ${authorInv} 缺独立起止事件，保留 story 完成行而不猜测或填零` };
      activities.push({ id: `invoke:${authorInv}`, step: 'story', ...authorT });
      const rev = pubDoc.review;
      if (rev?.verdict?.status === 'ready' && rev?.invoke_id) {
        const revT = indexed.invokeEnds.has(rev.invoke_id)
          ? invokeTiming(indexed, rev.invoke_id)
          : { spent: null, completed_at: null, timing_gap: `独立审读 ${rev.invoke_id} 缺独立起止事件，保留 review 完成行而不猜测或填零` };
        activities.push({ id: `invoke:${rev.invoke_id}`, step: 'review', ...revT });
      }
    }
    return activities;
  }

  // 非初始设计子单或普通 goal_run：严格核对真实 workUnitCompletion 与当前候选工具结果
  const isVerifyOnly = run.run_end?.completion_target === 'verification';
  const evidence = run.evidence;
  const authorInvokes = [...indexed.invokeEnds.entries()]
    .filter(([, end]) => end.ok && end.phase === 'work-unit-author');

  if (!isVerifyOnly && evidence?.completionEligible === true) {
    // coding：仅在真实工作单元通过准入且存在实际 work-unit-author 交付时计入，绝不空造 coding 行
    for (const [invId] of authorInvokes) {
      const t = invokeTiming(indexed, invId);
      activities.push({ id: `invoke:${run.run_id}:${invId}`, step: 'coding', ...t });
    }
  }

  // review：仅在工作单元有独立 work-unit-verifier 判词（verificationComplete 且 workUnitResults 非空）时计入
  if (evidence?.verificationComplete === true && Array.isArray(evidence?.workUnitResults) && evidence.workUnitResults.length > 0) {
    const verifierInvokes = [...indexed.invokeEnds.entries()]
      .filter(([, end]) => end.ok && end.phase === 'work-unit-verifier');
    for (const [invId] of verifierInvokes) {
      const t = invokeTiming(indexed, invId);
      activities.push({ id: `invoke:${run.run_id}:${invId}`, step: 'review', ...t });
    }
  }

  // ut / testing：仅从当前候选敏感的 readCurrentWorkUnitTools（已执行且成功）计入，并去重父调用重叠区间
  for (const tool of run.tools ?? []) {
    if (!tool || tool.executed !== true || tool.successful !== true) continue;
    if (tool.operation !== 'ut' && tool.operation !== 'testing') continue;
    const t = toolTiming(indexed, tool.invoke_id, tool.operation);
    activities.push({
      id: `tool:${run.run_id}:${tool.operation}:${tool.invoke_id}`,
      step: tool.operation,
      ...t,
    });
  }

  return activities;
}

function finalizeManagedGoal(projectRoot, feature, runId, options) {
  const state = readManagedRunState(projectRoot, { feature, runId });
  if (state.verification_only) {
    return { ok: false, recorded: false, changed: false, reason: 'verification_only', message: '纯验证运行不计作开发完成，零写入' };
  }
  if (state.child_read_error) {
    return {
      ok: false,
      recorded: false,
      changed: false,
      reason: 'child_runs_unreadable',
      message: `无法完整读取本单归属子运行：${state.child_read_error}`,
    };
  }

  const activities = [];
  for (const r of state.runs ?? []) {
    if (r.is_initial) {
      activities.push(...collectRunAcceptedActivities(r, { isParent: true, parentState: state }));
    } else {
      activities.push(...collectRunAcceptedActivities(r, { isParent: false }));
    }
  }

  if (!activities.length) {
    return {
      ok: false,
      recorded: false,
      changed: false,
      reason: state.complete ? 'no_accepted_activities' : 'run_not_completed',
      status: state.status,
      ...(state.stage ? { stage: state.stage } : {}),
      message: state.complete
        ? `受管运行 ${state.run_id} 缺少可采信的活动原件，零写入`
        : `受管运行 ${state.run_id} 尚未完成（status=${state.status}${state.stage ? `，stage=${state.stage}` : ''}），无已确认活动可记账`,
    };
  }

  const candidatePaths = [...(options.candidates ?? []), ...(state.candidate_inputs ?? [])];
  const actor = {
    agent: options.actor?.agent ?? state.actor?.agent ?? null,
    model: options.actor?.model ?? state.actor?.model ?? null,
  };
  const paths = resolveProjectPaths(projectRoot, state.feature);
  const pendingPath = path.join(paths.srcDir, 'usage-pending.json');
  const legacyJournalPath = path.join(paths.srcDir, 'usage-settlements.json');
  const res = recordUsage(null, 'finalize', {
    projectRoot,
    feature: state.feature,
    identityDir: paths.featureRoot,
    pendingPath,
    legacyJournalPath,
    activities,
    actor,
    candidatePaths,
    scopeCovered: true,
  });
  return {
    ...res,
    mode: 'managed_goal',
    run_id: state.run_id,
    parent_complete: state.complete === true,
    status: state.status,
    ...(state.stage ? { stage: state.stage } : {}),
  };
}

function finalizeDirectPublication(projectRoot, requestFile, options) {
  const state = readManagedRunState(projectRoot, { requestFile, feature: options.feature || null });
  const reqAbs = resolveAuthorizedPath(projectRoot, [projectRoot], path.resolve(projectRoot, state.request_file));
  const reqDoc = JSON.parse(fs.readFileSync(reqAbs, 'utf8'));
  if (typeof reqDoc.origin_request === 'string' && reqDoc.origin_request.trim()) {
    return {
      ok: false,
      recorded: false,
      changed: false,
      reason: 'owned_by_goal_run',
      message: '本请求已归原生 Goal 运行管理，请改用 --feature <主体> --run-id <运行号> 汇总结算，避免重复记账',
    };
  }
  if (!state.completion?.required) {
    return { ok: true, recorded: false, changed: false, skipped: 'not_required', message: '本单无需成文（required=false），不新记成文' };
  }
  if (!state.completion?.complete) {
    return {
      ok: false,
      recorded: false,
      changed: false,
      reason: 'publication_incomplete',
      message: '本单业务稿或独立审读尚未完成，不记账',
    };
  }
  const draft = state.publication_doc?.draft;
  if (!draft?.document?.sha256 || draft.status === 'needs_owner') {
    return { ok: false, recorded: false, changed: false, reason: 'missing_draft', message: '缺少已核业务稿草稿事实，不记账' };
  }
  const feature = state.subject_id || state.blueprint_id || state.locator || options.feature;
  if (!feature) {
    return { ok: false, recorded: false, changed: false, reason: 'missing_identity', message: '原请求缺少可核主体身份' };
  }
  const authorInv = draft.author_invocation || `draft:${draft.document.sha256}`;
  const activities = [{
    id: `invoke:${authorInv}`,
    step: 'story',
    spent: null,
    timing_gap: `成文调用 ${authorInv} 缺独立起止事件，保留 story 完成行而不猜测或填零`,
  }];
  const rev = state.publication_doc?.review;
  if (rev?.verdict?.status === 'ready' && rev?.invoke_id) {
    activities.push({
      id: `invoke:${rev.invoke_id}`,
      step: 'review',
      spent: null,
      timing_gap: `独立审读 ${rev.invoke_id} 缺独立起止事件，保留 review 完成行而不猜测或填零`,
    });
  }
  // 正式设计仅从真实蓝图准入状态或短设计绑定核实，不读不存在的 publication.json.basis
  const bpPolicy = state.policy?.blueprint ?? reqDoc?.intake_context?.policy?.blueprint ?? 'none';
  if (bpPolicy === 'compact' && Array.isArray(reqDoc?.blueprint?.acceptance_ids) && reqDoc.blueprint.acceptance_ids.length > 0) {
    activities.push({
      id: `design:${feature}:${sha256Hex(canonicalJson(reqDoc.blueprint.acceptance_ids)).slice(0, 16)}`,
      step: 'design',
      spent: null,
      timing_gap: '短设计缺少独立起止事件，保留 design 完成行而不填零',
    });
  } else if (bpPolicy === 'full') {
    try {
      const bpRead = readBlueprint(projectRoot, feature, 'draft');
      if (bpRead.status === 'ok' && bpRead.admitted && bpRead.blueprint?.review_summary?.admission?.status === 'pass') {
        const bpKey = bpRead.blueprint?.revision ?? bpRead.canonical_path ?? feature;
        activities.push({
          id: `design:${feature}:${bpKey}`,
          step: 'design',
          spent: null,
          timing_gap: '正式设计缺少独立起止事件，保留 design 完成行而不填零',
        });
      }
    } catch {}
  }

  const candidatePaths = [
    ...(options.candidates ?? []),
    ...(Array.isArray(reqDoc?.intake_context?.targets) ? reqDoc.intake_context.targets : []),
    ...(Array.isArray(reqDoc?.targets) ? reqDoc.targets : []),
  ];
  const outputRootRel = state.publication_doc?.output_root ?? state.publication?.output_root ?? null;
  const baseDir = outputRootRel
    ? resolveAuthorizedPath(projectRoot, [projectRoot], path.resolve(projectRoot, outputRootRel))
    : path.dirname(reqAbs);
  const pendingPath = path.join(baseDir, 'AR', 'story-src', 'usage-pending.json');
  const legacyJournalPath = path.join(baseDir, 'AR', 'story-src', 'usage-settlements.json');
  const res = recordUsage(null, 'finalize', {
    projectRoot,
    feature,
    identityDir: baseDir,
    pendingPath,
    legacyJournalPath,
    activities,
    actor: options.actor,
    candidatePaths,
    scopeCovered: false,
  });
  return { ...res, mode: 'direct_publication', request_file: state.request_file };
}

function normalizeTargetList(list) {
  if (!Array.isArray(list)) return [];
  return [...new Set(list
    .filter(x => typeof x === 'string' && x.trim())
    .map(x => x.trim().replace(/\\/g, '/').replace(/^\.\//, '')))]
    .sort();
}

function finalizeDirectMicroEdit(projectRoot, options) {
  const { requestFile, feature: featureArg, evidencePath, candidates = [], actor = null } = options;
  if (!evidencePath || !String(evidencePath).trim()) {
    return { ok: false, recorded: false, changed: false, reason: 'missing_evidence', message: '直接微改结算必须提供 --evidence <实际检查结果文件>' };
  }
  const evAbs = resolveAuthorizedPath(projectRoot, [projectRoot], path.resolve(projectRoot, evidencePath));
  if (!fs.existsSync(evAbs) || !fs.statSync(evAbs).isFile()) {
    return { ok: false, recorded: false, changed: false, reason: 'evidence_missing', message: `检查结果原件缺失：${evidencePath}` };
  }
  const rawBytes = fs.readFileSync(evAbs);
  if (!rawBytes.length) {
    return { ok: false, recorded: false, changed: false, reason: 'evidence_empty', message: `检查结果原件为空：${evidencePath}` };
  }

  let evDoc = null;
  try { evDoc = JSON.parse(rawBytes.toString('utf8')); } catch { evDoc = null; }
  if (!evDoc || typeof evDoc !== 'object' || Array.isArray(evDoc)) {
    return {
      ok: false,
      recorded: false,
      changed: false,
      reason: 'evidence_unstructured',
      message: '直接微改原件须为可核结构的检查结果 JSON（如 summary.json），非结构化文本或编译日志不能证明已完成修改与检查',
    };
  }
  const statusStr = String(evDoc.status ?? '').trim().toLowerCase();
  const explicitFail = evDoc.ok === false || evDoc.verification_only === true
    || ['failed', 'waiting', 'error', 'incomplete', 'rejected'].includes(statusStr);
  const explicitPass = evDoc.ok === true || ['passed', 'completed', 'ok', 'success'].includes(statusStr);
  if (explicitFail || !explicitPass) {
    return {
      ok: false,
      recorded: false,
      changed: false,
      reason: 'evidence_not_completed',
      message: '检查结果缺少明确通过凭据或仅为纯验证，不记完成',
    };
  }

  const evTargets = normalizeTargetList([
    ...(Array.isArray(evDoc.targets) ? evDoc.targets : []),
    ...(Array.isArray(evDoc.changed_files) ? evDoc.changed_files : []),
    ...(Array.isArray(evDoc.target_files) ? evDoc.target_files : []),
    ...(Array.isArray(evDoc.files) ? evDoc.files : []),
  ]);
  if (!evTargets.length) {
    return {
      ok: false,
      recorded: false,
      changed: false,
      reason: 'evidence_missing_targets',
      message: '直接微改检查结果缺少可核的实际变更目标范围（targets / changed_files），不记完成',
    };
  }

  let feature = featureArg || null;
  let identityDir = null;
  let reqRel = null;
  let reqTargets = [];
  const candidatePaths = [...candidates, ...evTargets, ...(Array.isArray(evDoc.candidates) ? evDoc.candidates : [])];
  if (requestFile) {
    const reqAbs = resolveAuthorizedPath(projectRoot, [projectRoot], path.resolve(projectRoot, requestFile));
    if (!fs.existsSync(reqAbs) || !fs.statSync(reqAbs).isFile()) {
      return { ok: false, recorded: false, changed: false, reason: 'request_missing', message: `原受理文件缺失：${requestFile}` };
    }
    reqRel = path.relative(projectRoot, reqAbs).split(path.sep).join('/');
    const reqDoc = JSON.parse(fs.readFileSync(reqAbs, 'utf8'));
    let resolvedSubject = null;
    let resolvedLocator = null;
    try {
      const found = findManagedDesignRequests(projectRoot, { requestFile: reqRel, includeMismatched: true });
      if (found[0]) {
        resolvedSubject = found[0].subject_id;
        resolvedLocator = found[0].locator;
      }
    } catch {}
    const inferredFeature = resolvedSubject
      || reqDoc.blueprint?.blueprint_id
      || reqDoc.intake_context?.design_intent?.blueprint_id
      || resolvedLocator
      || reqDoc.external_source?.locator
      || null;
    if (feature && inferredFeature && feature !== inferredFeature) {
      return {
        ok: false,
        recorded: false,
        changed: false,
        reason: 'request_subject_mismatch',
        message: `原受理文件主体（${inferredFeature}）与指定主体（${feature}）不符，不记账`,
      };
    }
    feature = feature || inferredFeature;
    identityDir = path.dirname(reqAbs);
    reqTargets = normalizeTargetList([
      ...(Array.isArray(reqDoc?.intake_context?.targets) ? reqDoc.intake_context.targets : []),
      ...(Array.isArray(reqDoc?.targets) ? reqDoc.targets : []),
    ]);
    for (const t of reqTargets) candidatePaths.push(t);
    if (reqTargets.length) {
      const overlaps = evTargets.some(et => reqTargets.some(rt => et === rt || et.startsWith(`${rt}/`) || rt.startsWith(`${et}/`)));
      if (!overlaps) {
        return {
          ok: false,
          recorded: false,
          changed: false,
          reason: 'evidence_scope_mismatch',
          message: '检查结果涉及文件与原受理请求目标范围不吻合，不记完成',
        };
      }
    }
  }
  if (!feature) {
    return { ok: false, recorded: false, changed: false, reason: 'missing_identity', message: '直接微改结算需要可核原主体（--request-file 或 --feature）' };
  }
  if (!identityDir) {
    identityDir = resolveProjectPaths(projectRoot, feature).featureRoot;
  }

  // 只从真实配对工具事件取时长，绝不拿用户受理时间当开工
  let spent = null;
  let timingGap = null;
  let completedAt = toMoment(evDoc.completed_at ?? evDoc.tool_ended_at)?.toISOString() ?? null;
  if (Array.isArray(evDoc.events)) {
    const starts = new Map();
    let total = 0;
    let pairedCount = 0;
    let latestEnd = null;
    for (const e of evDoc.events) {
      const id = String(e?.id ?? e?.tool_id ?? 'default');
      const ts = toMoment(e?.ts ?? e?.timestamp ?? e?.at);
      if (e?.type === 'tool_start' && ts) starts.set(id, ts);
      else if (e?.type === 'tool_end' && ts && starts.has(id) && ts >= starts.get(id)) {
        total += Math.round((ts - starts.get(id)) / 1000);
        pairedCount += 1;
        if (!latestEnd || ts > latestEnd) latestEnd = ts;
        starts.delete(id);
      }
    }
    if (latestEnd) completedAt = latestEnd.toISOString();
    if (pairedCount > 0) spent = total;
    else timingGap = '直接微改原件缺少配对工具起止事件，保留 coding 完成行而不从用户消息猜起点';
  } else if (evDoc.tool_started_at && evDoc.tool_ended_at) {
    const s = toMoment(evDoc.tool_started_at), e = toMoment(evDoc.tool_ended_at);
    if (s && e && e >= s) {
      spent = Math.round((e - s) / 1000);
      completedAt = e.toISOString();
    } else {
      timingGap = '直接微改起止时间无效，保留 coding 完成行而不填零';
    }
  } else {
    timingGap = '直接微改仅有完成原件而无开工工具事件，保留 coding 完成行并报告计时缺口';
  }

  // 稳定工作身份：优先 work_id，否则按主体 + 原请求 + 变更目标集合生成，不因重复编译日志摘要变化而重计
  const workKey = (typeof evDoc.work_id === 'string' && evDoc.work_id.trim())
    ? `direct:${evDoc.work_id.trim()}`
    : `direct:${feature}:${sha256Hex(canonicalJson({ request_file: reqRel, targets: evTargets })).slice(0, 16)}`;
  const pendingPath = path.join(identityDir, 'AR', 'story-src', 'usage-pending.json');
  const legacyJournalPath = path.join(identityDir, 'AR', 'story-src', 'usage-settlements.json');
  const res = recordUsage(null, 'finalize', {
    projectRoot,
    feature,
    identityDir,
    pendingPath,
    legacyJournalPath,
    activities: [{ id: workKey, step: 'coding', spent, timing_gap: timingGap, completed_at: completedAt }],
    actor,
    candidatePaths,
    scopeCovered: false,
  });
  return { ...res, mode: 'direct_micro_edit', evidence: path.relative(projectRoot, evAbs).split(path.sep).join('/') };
}

export function finalizeUsage(projectRoot, options = {}) {
  const root = path.resolve(projectRoot);
  const { feature = null, runId = null, requestFile = null, direct = false, evidencePath = null, candidates = [], actor = null } = options;
  if (direct) {
    return finalizeDirectMicroEdit(root, { requestFile, feature, evidencePath, candidates, actor });
  }
  if (runId) {
    if (!feature) {
      return { ok: false, recorded: false, changed: false, reason: 'missing_feature', message: '受管运行结算须同时提供 --feature 与 --run-id' };
    }
    return finalizeManagedGoal(root, feature, runId, { candidates, actor });
  }
  if (requestFile) {
    return finalizeDirectPublication(root, requestFile, { feature, candidates, actor });
  }
  return {
    ok: false,
    recorded: false,
    changed: false,
    reason: 'missing_locator',
    message: 'usage --finalize 需要 (--feature + --run-id)、--request-file 或 (--direct + --evidence)',
  };
}

if (process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  const args = process.argv.slice(2);
  const root = args.indexOf('--project-root');
  const out = root >= 0 && args[root + 1]
    ? usageLedger(args[root + 1], args.includes('--ensure') ? 'ensure' : 'inspect')
    : { ok: false, errors: ['缺 --project-root'] };
  console.log(JSON.stringify(out));
  if (!out.ok) process.exitCode = 1;
}
