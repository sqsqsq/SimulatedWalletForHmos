#!/usr/bin/env node
import * as fs from 'node:fs';
import * as path from 'node:path';
import { fileURLToPath } from 'node:url';
import { resolveAuthorizedPath, canonicalJson, sha256Hex } from '../../../../hooks/shared/paths.mjs';
import { resolveProjectPaths } from '../../../../hooks/shared/feature-paths.mjs';
import { parseYaml } from '../../../../hooks/shared/yaml.mjs';
import {
  readManagedRunState,
  findManagedDesignRequests,
  readBlueprint,
  isCompactPublicationBound,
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
const OLD_MSG = '使用记录仅支持 schema 1（不兼容编号直作键或含 name/version/features、start/verdict/completed/last_result 的历史格式，且不自动转换；原文件不改写）';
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
 * 其中一件不可读或缺失时不清空另一件，分别上报缺口。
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

// ─── 唯一账本写入原语（独立更新与当次结算共用） ──────────────────────────────────────────

const HEX64 = /^[0-9a-f]{64}$/i;

function resolveIdentityKey(projectRoot, allowedRoots, identityDir, feature, { stampAnchor = null, existingKey = null } = {}) {
  const identity = resolveAuthorizedPath(projectRoot, allowedRoots, path.join(identityDir, CONTRACT.identity_file));
  if (!fs.existsSync(identity)) {
    if (existingKey) throw new UsageError('原结算身份 .usage-id 遗失，请按原记录恢复');
    const parsedAnchor = toMoment(stampAnchor);
    if (!parsedAnchor) {
      const err = new UsageError('缺少可信原始时间且无既有 .usage-id，拒绝以结算时刻开户');
      err.reason = 'missing_origin_timestamp';
      throw err;
    }
    fs.mkdirSync(identityDir, { recursive: true });
    fs.writeFileSync(identity, parsedAnchor.toISOString().replace(/[-:]/g, '') + '\n', { flag: 'wx' });
  }
  const stamp = fs.readFileSync(identity, 'utf8').trim();
  if (!STAMP_RE.test(stamp)) throw new UsageError('本单 .usage-id 损坏，请恢复原始身份');
  const key = `${feature}-${stamp}`;
  if (existingKey && existingKey !== key) throw new UsageError('与本单已结算身份不符');
  return { key, stamp, identity, missingOriginStamp: false };
}

function mergeNodeIdentity(node, incoming, { isOlderBackfill = false } = {}) {
  for (const field of ['ext', 'fw', 'agent', 'model']) {
    const val = typeof incoming?.[field] === 'string' && incoming[field].trim() ? incoming[field].trim() : null;
    if (!val) continue;
    if (!isOlderBackfill || !node[field]) {
      node[field] = val;
    }
  }
}

function commitLedgerAtomically(file, data) {
  parseUsage(Buffer.from(JSON.stringify(data)), file);
  writeJsonAtomic(file, data);
  if (canonicalJson(loadUsage(file)) !== canonicalJson(data)) {
    throw new UsageError('账本替换后读回不一致');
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
    if (!end) throw new UsageError('缺有效完成时间，无法确认本轮更新完成事实');
    const { data } = snapshot(file);
    // 已关闭且有既有 .usage-id 时即使起点缺失也保留完成与轮次；无既有身份且缺起点时由 resolveIdentityKey 拒绝猜钟
    const { key } = resolveIdentityKey(request.root, [request.featureRoot], request.featureRoot, request.feature, {
      stampAnchor: start ? record.started_at : null,
      existingKey: record.usage?.key ?? null,
    });
    const node = data.requirements[key] ??= { ext: null, fw: null, agent: null, model: null, steps: {} };
    const prior = node.steps[UPDATE] ?? {};
    const { ext = null, fw = null, agent = null, model = null, gaps = [] } = record.completed_by ?? {};
    const warnings = [...gaps];
    if (!agent || !model) warnings.push('本次执行者或模型未获确证');
    if (!record.completed_by) warnings.push('原完成记录没有版本依据，不能从补记环境推断');
    const hasValidRange = Boolean(start && end >= start);
    const elapsed = hasValidRange ? Math.round((end - start) / 1000) : null;
    if (!hasValidRange) warnings.push('本轮缺少有效起点时间，已保留完成与轮次，耗时记为未取得');
    else if (!elapsed) warnings.push('本轮耗时不足可记精度');
    const result = {
      recorded: true,
      changed: false,
      key,
      warnings,
      timing_missing: !hasValidRange,
      timing: hasValidRange ? '本轮起止间的经过时间，含等待和中断' : '起点缺失或无效，已保留本轮完成与轮次，耗时未取得',
    };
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
    const pendingFile = path.join(request.srcDir, 'usage-pending.json');
    let latestFinalized = null;
    if (fs.existsSync(pendingFile)) {
      try {
        const pm = JSON.parse(fs.readFileSync(pendingFile, 'utf8'));
        latestFinalized = toMoment(pm?.last_completed_at);
      } catch {}
    }
    const isOlder = settled.some(other => other.end >= end) || Boolean(latestFinalized && latestFinalized >= end);
    const after = { ...prior, rounds: (prior.rounds ?? 0) + 1 };
    if (Number.isInteger(elapsed) && elapsed > 0) after.spent = (prior.spent ?? 0) + elapsed;
    record.usage = { key, before: prior, after };
    writeJsonAtomic(original, record);
    node.steps[UPDATE] = after;
    mergeNodeIdentity(node, { ext, fw, agent, model }, { isOlderBackfill: isOlder });
    commitLedgerAtomically(file, data);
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

  // 兼容读取既有的已确认活动键，不修改旧记录文件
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
    const { key, missingOriginStamp } = resolveIdentityKey(projectRoot, [projectRoot], identityDir, feature, {
      stampAnchor,
      existingKey: marker.key ?? null,
    });
    marker.key = key;

    const warnings = [];
    const timingGaps = [];
    if (missingOriginStamp) {
      timingGaps.push('原单缺少原始开工时间戳，已保留计时缺口而不以结算时刻代替开工时间');
    }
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

    // 2) 去重筛选本次新增活动（不改写 story update；支持 aliases 兼容历史已结账旧格式 ID）
    const seenInBatch = new Set();
    const added = [];
    const reused = [];
    for (const act of activities) {
      if (!act || !STEPS.includes(act.step) || act.step === UPDATE) continue;
      if (seenInBatch.has(act.id)) continue;
      seenInBatch.add(act.id);
      const matchedAlias = Array.isArray(act.aliases) ? act.aliases.find(a => confirmedSet.has(a)) : null;
      if (confirmedSet.has(act.id) || matchedAlias) {
        reused.push({ id: matchedAlias || act.id, step: act.step });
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

    const batchMoments = applied.map(a => toMoment(a.completed_at)).filter(Boolean);
    const latestBatchMoment = batchMoments.length
      ? new Date(Math.max(...batchMoments.map(d => d.getTime())))
      : null;
    const latestBatchIso = latestBatchMoment ? latestBatchMoment.toISOString() : null;
    const prevMoment = toMoment(marker.last_completed_at);
    const isOlderBackfill = Boolean(latestBatchMoment && prevMoment && latestBatchMoment < prevMoment);

    const envInfo = isOlderBackfill
      ? { agent: actor?.agent ?? null, model: actor?.model ?? null, ext: null, fw: null, gaps: ['旧轮补记未取得原活动版本，不以补记环境版本覆盖原版本'] }
      : readEnvironmentVersions(projectRoot, actor);
    warnings.push(...envInfo.gaps);
    if (!envInfo.agent || !envInfo.model) warnings.push('本次执行者或模型未获确证');
    mergeNodeIdentity(node, envInfo, { isOlderBackfill });

    const afterSteps = JSON.parse(JSON.stringify(node.steps));
    marker.pending = {
      had_node: hadNode,
      before_steps: beforeSteps,
      after_steps: afterSteps,
      new_ids: applied.map(a => a.id),
      completed_at: latestBatchIso,
    };
    writeJsonAtomic(pendingPath, marker);

    commitLedgerAtomically(file, data);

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

function collectRunAcceptedActivities(run) {
  const activities = [];
  const indexed = indexRunTimings(run.events ?? []);
  for (const act of run.accepted_activities ?? []) {
    if (!act || !act.id || !STEPS.includes(act.step) || act.step === UPDATE) continue;
    if (act.kind === 'tool' && act.invoke_id && act.operation) {
      const t = toolTiming(indexed, act.invoke_id, act.operation);
      activities.push({ id: act.id, step: act.step, ...t });
    } else if (act.kind === 'invoke' && act.invoke_id) {
      const t = indexed.invokeEnds.has(act.invoke_id)
        ? invokeTiming(indexed, act.invoke_id)
        : { spent: null, completed_at: null, timing_gap: `已采信调用 ${act.invoke_id} 缺独立起止事件，保留 ${act.step} 完成行而不猜测或填零` };
      activities.push({ id: act.id, step: act.step, ...t });
    } else {
      activities.push({
        id: act.id,
        step: act.step,
        spent: null,
        completed_at: run.run_end?.ts ?? null,
        timing_gap: act.timing_gap ?? `活动 ${act.id} 未归属到单一调用，保留 ${act.step} 完成行而不填零`,
      });
    }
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
    activities.push(...collectRunAcceptedActivities(r));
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
  const firstStartIso = Number.isFinite(state.delivery_activity?.first_start_ms)
    ? new Date(state.delivery_activity.first_start_ms).toISOString()
    : null;
  const earliestEventTs = (state.events ?? []).map(ev => toMoment(ev?.ts ?? ev?.timestamp)).filter(Boolean)[0]?.toISOString() ?? null;
  const stampAnchor = state.created_at ?? firstStartIso ?? earliestEventTs ?? null;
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
    stampAnchor,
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
  // 正式设计复用宿主短设计验收绑定与蓝图准入判定，不以编号数组长度代替宿主绑定校验
  const bpPolicy = state.policy?.blueprint ?? reqDoc?.intake_context?.policy?.blueprint ?? 'none';
  if (bpPolicy === 'compact' && isCompactPublicationBound(projectRoot, { blueprintId: feature, requestFile: state.request_file })) {
    activities.push({
      id: `design:${feature}:${sha256Hex(canonicalJson(reqDoc?.blueprint?.acceptance_ids ?? [])).slice(0, 16)}`,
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
    : resolveProjectPaths(projectRoot, feature).featureRoot;
  const stampAnchor = reqDoc?.created_at ?? reqDoc?.intake_context?.user?.at ?? reqDoc?.intake_context?.user?.timestamp ?? draft.created_at ?? null;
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
    stampAnchor,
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

function parseDirectProducerEvidence(projectRoot, evDoc) {
  // 1) 请求级检查报告原件（summary.json / script-report.json）
  if (evDoc.subject === 'request' && evDoc.completion_target === 'request') {
    const reqFile = typeof evDoc.request_file === 'string' && evDoc.request_file.trim()
      ? evDoc.request_file.trim().replace(/\\/g, '/') : null;
    const reqSha = typeof evDoc.request_sha256 === 'string' && HEX64.test(evDoc.request_sha256)
      ? evDoc.request_sha256.toLowerCase() : null;
    const gateFp = typeof evDoc.gate_fingerprint === 'string' && evDoc.gate_fingerprint.trim()
      ? evDoc.gate_fingerprint.trim() : null;
    if (!reqFile || !reqSha || !gateFp) {
      return { ok: false, reason: 'unrecognized_producer_evidence', message: '请求检查报告缺少 request_file / request_sha256 / gate_fingerprint 原件字段，不记完成' };
    }
    const verdict = String(evDoc.verdict ?? evDoc.summary?.verdict ?? '').trim().toUpperCase();
    const failCount = Number(evDoc.fail ?? evDoc.summary?.fail ?? 0);
    const blockerCount = Number(evDoc.blockers ?? evDoc.summary?.blockers ?? 0);
    if (verdict !== 'PASS' || failCount > 0 || blockerCount > 0 || evDoc.verification_only === true) {
      return { ok: false, reason: 'evidence_not_completed', message: '请求检查报告未通过或为纯验证，不记完成' };
    }
    const reqAbs = resolveAuthorizedPath(projectRoot, [projectRoot], path.resolve(projectRoot, reqFile));
    if (!fs.existsSync(reqAbs) || !fs.statSync(reqAbs).isFile()) {
      return { ok: false, reason: 'request_missing', message: `检查报告指向的原受理文件缺失：${reqFile}` };
    }
    if (sha256Hex(fs.readFileSync(reqAbs)) !== reqSha) {
      return { ok: false, reason: 'request_sha_mismatch', message: `检查报告的 request_sha256 与原受理文件 ${reqFile} 不符，不记完成` };
    }
    if (evDoc.evidence?.script_report && evDoc.evidence?.script_report_sha256) {
      const srAbs = resolveAuthorizedPath(projectRoot, [projectRoot], path.resolve(projectRoot, evDoc.evidence.script_report));
      if (!fs.existsSync(srAbs) || !fs.statSync(srAbs).isFile()
        || sha256Hex(fs.readFileSync(srAbs)) !== String(evDoc.evidence.script_report_sha256).toLowerCase()) {
        return { ok: false, reason: 'script_report_mismatch', message: '检查报告指向的 script-report.json 缺失或摘要不符，不记完成' };
      }
    }
    const rawTargets = Array.isArray(evDoc.targets) ? evDoc.targets : [];
    const boundTargets = rawTargets
      .filter(t => t && typeof t.path === 'string' && t.path.trim() && HEX64.test(String(t.sha256 ?? '')))
      .map(t => ({ path: t.path.trim().replace(/\\/g, '/').replace(/^\.\//, ''), sha256: String(t.sha256).toLowerCase() }))
      .sort((a, b) => (a.path < b.path ? -1 : a.path > b.path ? 1 : 0));
    if (!boundTargets.length || boundTargets.length !== rawTargets.length) {
      return { ok: false, reason: 'evidence_missing_targets', message: '请求检查报告缺少带 64 位摘要的实际目标集合（targets），不记完成' };
    }
    const phase = String(evDoc.phase ?? '').trim().toLowerCase();
    const step = ['coding', 'review', 'ut', 'testing'].includes(phase) ? phase : 'coding';
    const completedAt = toMoment(evDoc.timestamp)?.toISOString() ?? null;
    return {
      ok: true,
      producer: 'request_report',
      step,
      requestFile: reqFile,
      targets: boundTargets.map(t => t.path),
      changeFingerprint: sha256Hex(canonicalJson(boundTargets)),
      spent: null,
      completedAt,
      timingGap: '请求检查报告无独立开工事件，保留完成行并报告计时缺口',
      originTimestamp: completedAt,
    };
  }

  // 2) 编译/架构检查报告原件（compile-report.json）
  if (Array.isArray(evDoc.checks) && evDoc.checks.length > 0 && ('execution' in evDoc || 'architecture_analyzed' in evDoc)) {
    if (evDoc.verification_only === true) {
      return { ok: false, reason: 'evidence_not_completed', message: '纯验证结果不记作开发完成' };
    }
    const hasBlockingFail = evDoc.checks.some(c => !c || typeof c !== 'object'
      || ['FAIL', 'ERROR'].includes(String(c.status ?? '').toUpperCase())
      || (String(c.status ?? '').toUpperCase() === 'SKIP' && String(c.severity ?? '').toUpperCase() === 'BLOCKER'));
    const execOk = evDoc.execution?.executed === true && evDoc.execution?.exitCode === 0;
    const archOk = Number(evDoc.architecture_analyzed) > 0
      && evDoc.checks.some(c => String(c?.status ?? '').toUpperCase() === 'PASS')
      && !evDoc.checks.some(c => String(c?.status ?? '').toUpperCase() === 'WARN');
    if (hasBlockingFail || (!execOk && !archOk)) {
      return { ok: false, reason: 'evidence_not_completed', message: '编译/架构检查报告未实际执行通过，不记完成' };
    }
    const reqFile = typeof evDoc.request_file === 'string' && evDoc.request_file.trim()
      ? evDoc.request_file.trim().replace(/\\/g, '/') : null;
    const intake = evDoc.intake_context && typeof evDoc.intake_context === 'object' ? evDoc.intake_context : null;
    const hasIntakeOrigin = Boolean(intake?.session_id && intake?.user?.id);
    if (!reqFile && !hasIntakeOrigin) {
      return { ok: false, reason: 'unrecognized_producer_evidence', message: '编译检查报告缺少可追溯的原请求（request_file）或会话来源（intake_context），不记完成' };
    }
    // 有 request_file 时从顶层 targets / content_fingerprint 核对；无 request_file 时从 intake_context.targets / intake_context.content_fingerprint 核对
    const targets = normalizeTargetList(reqFile ? (evDoc.targets ?? intake?.targets) : intake?.targets);
    if (!targets.length) {
      return { ok: false, reason: 'evidence_missing_targets', message: '编译检查报告缺少可核目标列表，无目标编译不计开发完成' };
    }
    const rawFp = reqFile ? (evDoc.content_fingerprint ?? intake?.content_fingerprint) : intake?.content_fingerprint;
    const contentFp = typeof rawFp === 'string' && HEX64.test(rawFp) ? rawFp.toLowerCase() : null;
    if (!contentFp) {
      return { ok: false, reason: 'unrecognized_producer_evidence', message: '编译检查报告缺少 64 位目标内容指纹（content_fingerprint），无法区分同一工作与新改动' };
    }
    // 若报告记录了对照变更集且明确为空（无真实变更），单独一次无改动编译不计开发完成
    if (Array.isArray(evDoc.comparison_candidates) && evDoc.comparison_candidates.length === 0) {
      return { ok: false, reason: 'no_effective_changes', message: '编译检查报告对照变更集为空（无改动编译），不计开发完成' };
    }
    const durationMs = Number(evDoc.execution?.durationMs);
    const hasDuration = Number.isFinite(durationMs) && durationMs >= 0;
    const completedAt = toMoment(evDoc.timestamp ?? evDoc.completed_at)?.toISOString() ?? null;
    const originTs = toMoment(intake?.user?.at ?? intake?.user?.timestamp)?.toISOString() ?? completedAt;
    return {
      ok: true,
      producer: 'compile_report',
      step: 'coding',
      requestFile: reqFile,
      targets,
      changeFingerprint: contentFp,
      spent: hasDuration ? Math.round(durationMs / 1000) : null,
      completedAt,
      timingGap: hasDuration ? null : '编译检查报告缺少实测时长（execution.durationMs），保留 coding 完成行并报告计时缺口',
      originTimestamp: originTs,
    };
  }

  return {
    ok: false,
    reason: 'unrecognized_producer_evidence',
    message: '检查结果不符合已采用项目生产者原件格式（须为编译或请求检查原件），拒绝手拼或普通 JSON，零写入',
  };
}

const ACTIVE_RUN_STATUSES = new Set(['RUNNING', 'WAITING', 'PENDING', 'IN_PROGRESS']);
const VALID_FEATURE_ID_RE = /^[A-Za-z0-9][A-Za-z0-9._-]*$/;

function isRequestLevelCompleted(projectRoot, reqRel, reqAbs, detail = null) {
  const sumPath = path.join(path.dirname(reqAbs), 'summary.json');
  if (!fs.existsSync(sumPath) || !fs.statSync(sumPath).isFile()) return false;
  try {
    const sum = JSON.parse(fs.readFileSync(sumPath, 'utf8'));
    if (!sum || typeof sum !== 'object' || sum.verdict !== 'PASS') return false;
    if ((sum.fail ?? 0) !== 0 || (sum.blockers ?? 0) !== 0) return false;
    if (sum.request_file && String(sum.request_file).trim().replace(/\\/g, '/').replace(/^\.\//, '') !== reqRel) return false;
    if (sum.request_sha256 && !detail) {
      const actualSha = sha256Hex(fs.readFileSync(reqAbs));
      if (String(sum.request_sha256).replace(/^sha256:/i, '').trim().toLowerCase() !== actualSha) return false;
    }
    return true;
  } catch {
    return false;
  }
}

function inspectSubjectManagedGovernance(projectRoot, feature, {
  canonicalReqRel = null,
  reqDoc = null,
  evIntake = null,
  hasExplicitRequest = false,
} = {}) {
  const hasFramework = fs.existsSync(path.join(projectRoot, 'framework', 'harness', 'package.json'));
  const identityDir = resolveProjectPaths(projectRoot, feature).featureRoot;

  // 1) 检查主体 goal-runs（含 initial_design_delivery 的所有 runs[] 子运行）：任何活动/无有效终态/缺 manifest/损坏运行均阻断
  const goalRunsDir = path.join(identityDir, 'goal-runs');
  const completedGoalManifests = new Set();
  if (fs.existsSync(goalRunsDir)) {
    let entries;
    try { entries = fs.readdirSync(goalRunsDir, { withFileTypes: true }); }
    catch (err) {
      return {
        blocked: true,
        reason: 'active_managed_run',
        detail_reason: 'managed_state_unreadable',
        message: `无法读取主体 ${feature} 的受管运行目录（${err?.message ?? err}），拒绝走 --direct 旁路，零写入`,
      };
    }
    for (const ent of entries) {
      if (!ent.isDirectory()) continue;
      const runDir = path.join(goalRunsDir, ent.name);
      const manifestPath = path.join(runDir, 'manifest.json');
      if (!fs.existsSync(manifestPath)) {
        return {
          blocked: true,
          reason: 'active_managed_run',
          detail_reason: 'managed_state_unreadable',
          message: `主体 ${feature} 的受管运行目录 ${ent.name} 缺少 manifest.json，无法核实运行状态，拒绝走 --direct，零写入`,
        };
      }
      let runId = ent.name;
      try {
        const mf = JSON.parse(fs.readFileSync(manifestPath, 'utf8'));
        if (typeof mf?.run_id === 'string' && mf.run_id.trim()) runId = mf.run_id.trim();
      } catch (err) {
        return {
          blocked: true,
          reason: 'active_managed_run',
          detail_reason: 'managed_state_unreadable',
          message: `主体 ${feature} 的受管运行清单损坏不可读（${ent.name}：${err?.message ?? err}），拒绝走 --direct，零写入`,
        };
      }
      if (!hasFramework) {
        return {
          blocked: true,
          reason: 'active_managed_run',
          detail_reason: 'managed_state_unreadable',
          message: `检测到主体 ${feature} 的受管运行 ${runId} 但缺少宿主运行时，无法确认运行已终结，零写入`,
        };
      }
      let state;
      try {
        state = readManagedRunState(projectRoot, { feature, runId });
      } catch (err) {
        return {
          blocked: true,
          reason: 'active_managed_run',
          detail_reason: 'managed_state_unreadable',
          message: `无法核实主体 ${feature} 受管运行 ${runId} 状态（${err?.message ?? err}），拒绝走 --direct，零写入`,
        };
      }
      if (state.child_read_error) {
        return {
          blocked: true,
          reason: 'active_managed_run',
          detail_reason: 'managed_state_unreadable',
          message: `主体 ${feature} 受管运行 ${runId} 子运行不可读（${state.child_read_error}），拒绝走 --direct，零写入`,
        };
      }
      const parentStatus = String(state.status ?? state.run_end?.status ?? '').trim().toUpperCase();
      const parentActive = !parentStatus || ACTIVE_RUN_STATUSES.has(parentStatus)
        || (state.kind === 'initial_design_delivery' && !state.complete && !state.run_end?.status);
      const childActive = (state.runs ?? []).some(r => {
        const st = String(r?.run_end?.status ?? '').trim().toUpperCase();
        return !st || ACTIVE_RUN_STATUSES.has(st);
      });
      if (parentActive || childActive) {
        return {
          blocked: true,
          reason: 'active_managed_run',
          run_id: runId,
          message: `主体 ${feature} 存在尚未终结的受管运行 ${runId}（status=${parentStatus || 'RUNNING'}），不得借 --direct 直接结算，请沿原运行收口`,
        };
      }
      const allChildrenCompleted = (state.runs ?? []).every(r =>
        String(r?.run_end?.status ?? '').trim().toUpperCase() === 'COMPLETED',
      );
      if (parentStatus === 'COMPLETED' && state.complete === true && allChildrenCompleted) {
        completedGoalManifests.add(path.relative(projectRoot, manifestPath).split(path.sep).join('/'));
      }
    }
  }

  // 2) 双分支统一扫描同主体受管设计请求：未正式完结的中大型/完整蓝图/成文独审单，或同委托完整单均禁止借 --direct 旁路
  const isFullManagedReq = (doc, detail) => {
    const scale = doc?.intake_context?.policy?.selected ?? detail?.policy?.selected ?? null;
    const bpPolicy = doc?.intake_context?.policy?.blueprint ?? detail?.policy?.blueprint ?? null;
    const hasOrigin = typeof doc?.origin_request === 'string' && doc.origin_request.trim().length > 0;
    const pubReq = Boolean(detail?.publication?.required && detail?.publication?.review_required);
    return ['medium', 'complex'].includes(scale) || bpPolicy === 'full' || hasOrigin || pubReq;
  };

  const candidates = new Map();
  if (hasExplicitRequest && canonicalReqRel && reqDoc) {
    candidates.set(canonicalReqRel, { request_file: canonicalReqRel, doc: reqDoc });
  }
  if (hasFramework) {
    let rows = [];
    try {
      rows = findManagedDesignRequests(projectRoot, { feature });
    } catch (err) {
      return {
        blocked: true,
        reason: 'active_managed_run',
        detail_reason: 'managed_state_unreadable',
        message: `检索主体 ${feature} 受管设计请求失败（${err?.message ?? err}），拒绝走 --direct，零写入`,
      };
    }
    for (const row of rows) {
      const normRel = String(row.request_file).replace(/\\/g, '/').replace(/^\.\//, '');
      if (!candidates.has(normRel)) candidates.set(normRel, { request_file: normRel, doc: null });
    }
  }

  const openRequests = [];
  for (const [reqRel, entry] of candidates) {
    let abs;
    let doc = entry.doc;
    try {
      abs = resolveAuthorizedPath(projectRoot, [projectRoot], path.resolve(projectRoot, reqRel));
      if (!doc) doc = JSON.parse(fs.readFileSync(abs, 'utf8'));
    } catch (err) {
      return {
        blocked: true,
        reason: 'active_managed_run',
        detail_reason: 'managed_state_unreadable',
        message: `主体 ${feature} 受管请求 ${reqRel} 不可读（${err?.message ?? err}），拒绝走 --direct，零写入`,
      };
    }
    let detail = null;
    if (hasFramework && doc?.phase === 'component-design') {
      try {
        detail = readManagedRunState(projectRoot, { requestFile: reqRel, feature });
      } catch (err) {
        return {
          blocked: true,
          reason: 'active_managed_run',
          detail_reason: 'managed_state_unreadable',
          message: `主体 ${feature} 受管请求 ${reqRel} 状态不可读（${err?.message ?? err}），拒绝走 --direct，零写入`,
        };
      }
    }
    const originRef = typeof doc?.origin_request === 'string' && doc.origin_request.trim()
      ? doc.origin_request.trim().replace(/\\/g, '/') : null;
    const originDone = Boolean(originRef && completedGoalManifests.has(originRef));
    const pubRequired = Boolean(detail?.publication?.required);
    const pubDone = pubRequired ? detail?.completion?.complete === true : false;
    const reqReportDone = (!originRef && !pubRequired) ? isRequestLevelCompleted(projectRoot, reqRel, abs, detail) : false;
    const fullDone = originRef
      ? (originDone && (!pubRequired || pubDone))
      : (pubRequired ? pubDone : reqReportDone);

    const docSid = doc?.intake_context?.session_id ?? null;
    const docUid = doc?.intake_context?.user?.id ?? null;
    const evSid = evIntake?.session_id ?? null;
    const evUid = evIntake?.user?.id ?? null;
    const hasDistinctNewDelegation = Boolean(docSid && docUid && evSid && evUid && (docSid !== evSid || docUid !== evUid));
    const sameDelegation = Boolean(
      (evSid && evUid && docSid === evSid && docUid === evUid)
      || (hasExplicitRequest && reqRel === canonicalReqRel && !hasDistinctNewDelegation),
    );

    if (isFullManagedReq(doc, detail)) {
      if (sameDelegation || !fullDone) {
        return {
          blocked: true,
          reason: 'full_delivery_cannot_use_direct',
          request_file: reqRel,
          message: `主体 ${feature} 存在未正式完结或同委托的完整交付/受管成文请求（${reqRel}），不得借 --direct 直接微改结算，请沿原受管交付入口收口`,
        };
      }
    } else if (!fullDone) {
      openRequests.push(reqRel);
    }
  }
  return { blocked: false, openRequests };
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
      message: '直接微改原件须为可核结构的生产者检查报告 JSON（compile-report.json / summary.json），非结构化文本或日志不能证明完成',
    };
  }

  const parsedEv = parseDirectProducerEvidence(projectRoot, evDoc);
  if (!parsedEv.ok) {
    return { ok: false, recorded: false, changed: false, reason: parsedEv.reason, message: parsedEv.message };
  }

  const normalizedCliReq = requestFile ? requestFile.trim().replace(/\\/g, '/').replace(/^\.\//, '') : null;
  if (normalizedCliReq && parsedEv.requestFile && normalizedCliReq !== parsedEv.requestFile) {
    return {
      ok: false,
      recorded: false,
      changed: false,
      reason: 'evidence_request_mismatch',
      message: `检查报告绑定的原请求（${parsedEv.requestFile}）与 --request-file（${normalizedCliReq}）不一致，不记完成`,
    };
  }
  const canonicalReqRel = parsedEv.requestFile || normalizedCliReq || null;
  let feature = featureArg ? String(featureArg).trim() : null;
  if (feature && (/^cu-/i.test(feature) || !VALID_FEATURE_ID_RE.test(feature))) {
    return {
      ok: false,
      recorded: false,
      changed: false,
      reason: 'invalid_feature_id',
      message: `无效或变更单元编码主体（${feature}）不得走 --direct 直接微改结算，请核对原主体或沿受管运行结算`,
    };
  }

  let reqDoc = null;
  let reqAbs = null;
  const candidatePaths = [...candidates, ...parsedEv.targets];
  const evIntake = evDoc.intake_context && typeof evDoc.intake_context === 'object' ? evDoc.intake_context : null;

  if (canonicalReqRel) {
    reqAbs = resolveAuthorizedPath(projectRoot, [projectRoot], path.resolve(projectRoot, canonicalReqRel));
    if (!fs.existsSync(reqAbs) || !fs.statSync(reqAbs).isFile()) {
      return { ok: false, recorded: false, changed: false, reason: 'request_missing', message: `原受理文件缺失：${canonicalReqRel}` };
    }
    reqDoc = JSON.parse(fs.readFileSync(reqAbs, 'utf8'));
    if (reqDoc.verification_only === true || reqDoc.requested_result === 'verification') {
      return { ok: false, recorded: false, changed: false, reason: 'verification_only', message: '原请求为纯验证请求，不记开发完成' };
    }
    let resolvedSubject = null;
    let resolvedLocator = null;
    try {
      const found = findManagedDesignRequests(projectRoot, { requestFile: canonicalReqRel, includeMismatched: true });
      if (found[0]) {
        resolvedSubject = found[0].subject_id;
        resolvedLocator = found[0].locator;
      }
    } catch {}
    const explicitSubjectCandidates = [
      resolvedSubject,
      reqDoc.blueprint?.ref?.blueprint_id,
      reqDoc.blueprint?.blueprint_id,
      reqDoc.intake_context?.design_intent?.blueprint_id,
      reqDoc.change_unit_id,
      reqDoc.feature,
    ].filter(v => typeof v === 'string' && v.trim());
    const cuSubject = explicitSubjectCandidates.find(v => /^cu-/i.test(v.trim()));
    if (cuSubject) {
      return {
        ok: false,
        recorded: false,
        changed: false,
        reason: 'invalid_feature_id',
        message: `原受理文件指向变更单元编码主体（${cuSubject}），不得走 --direct 直接微改结算，请沿受管运行结算`,
      };
    }
    const inferredFeature = explicitSubjectCandidates[0]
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
    const reqTargets = normalizeTargetList([
      ...(Array.isArray(reqDoc?.intake_context?.targets) ? reqDoc.intake_context.targets : []),
      ...(Array.isArray(reqDoc?.targets) ? reqDoc.targets.map(t => (typeof t === 'string' ? t : t?.path)) : []),
      ...(Array.isArray(reqDoc?.bindings) ? reqDoc.bindings.map(b => b?.path) : []),
    ]);
    for (const t of reqTargets) candidatePaths.push(t);
    if (reqTargets.length) {
      const allCovered = parsedEv.targets.every(et => reqTargets.some(rt => et === rt || et.startsWith(`${rt}/`)));
      if (!allCovered) {
        return {
          ok: false,
          recorded: false,
          changed: false,
          reason: 'evidence_scope_mismatch',
          message: '检查结果包含超出原受理请求目标范围的文件，不记完成',
        };
      }
    }
  } else {
    const intakeFeature = evIntake?.design_intent?.blueprint_id ?? null;
    if (feature && intakeFeature && feature !== intakeFeature) {
      return { ok: false, recorded: false, changed: false, reason: 'request_subject_mismatch', message: `检查报告主体（${intakeFeature}）与指定主体（${feature}）不符，不记账` };
    }
    feature = feature || intakeFeature;
  }

  if (!feature || /^cu-/i.test(feature) || !VALID_FEATURE_ID_RE.test(feature)) {
    return { ok: false, recorded: false, changed: false, reason: feature ? 'invalid_feature_id' : 'missing_identity', message: '直接微改结算需要合法的非 cu-* 原主体（无法从原请求或 --feature 确定同一工作）' };
  }

  // 双分支统一反查同主体受管运行与受管完整交付请求（严禁经 --feature 绕过）
  const gov = inspectSubjectManagedGovernance(projectRoot, feature, {
    canonicalReqRel,
    reqDoc,
    evIntake,
    hasExplicitRequest: Boolean(canonicalReqRel),
  });
  if (gov.blocked) {
    return {
      ok: false,
      recorded: false,
      changed: false,
      reason: gov.reason,
      ...(gov.detail_reason ? { detail_reason: gov.detail_reason } : {}),
      ...(gov.run_id ? { run_id: gov.run_id } : {}),
      ...(gov.request_file ? { request_file: gov.request_file } : {}),
      message: gov.message,
    };
  }

  // 按实际委托确定性构造 originKey 与 workKey，并兼容历史已结账旧格式 ID
  const evSid = typeof evIntake?.session_id === 'string' && evIntake.session_id.trim() ? evIntake.session_id.trim() : null;
  const evUid = typeof evIntake?.user?.id === 'string' && evIntake.user.id.trim() ? evIntake.user.id.trim() : null;
  const reqSid = typeof reqDoc?.intake_context?.session_id === 'string' && reqDoc.intake_context.session_id.trim()
    ? reqDoc.intake_context.session_id.trim() : null;
  const reqUid = typeof reqDoc?.intake_context?.user?.id === 'string' && reqDoc.intake_context.user.id.trim()
    ? reqDoc.intake_context.user.id.trim() : null;
  if (evSid && evUid && reqSid && reqUid && (evSid !== reqSid || evUid !== reqUid)) {
    return {
      ok: false,
      recorded: false,
      changed: false,
      reason: 'evidence_origin_mismatch',
      message: '检查报告的会话/用户身份与原受理请求不一致，不记完成',
    };
  }
  let originKey;
  if (evSid && evUid) {
    originKey = sha256Hex(`${evSid}\n${evUid}`).slice(0, 16);
  } else if (canonicalReqRel) {
    originKey = sha256Hex(canonicalReqRel).slice(0, 16);
  } else if (gov.openRequests.length > 1) {
    return {
      ok: false,
      recorded: false,
      changed: false,
      reason: 'ambiguous_managed_requests',
      message: `主体 ${feature} 存在多份未决请求（${gov.openRequests.join('、')}）且检查报告缺少会话身份，请显式传 --request-file 归属`,
    };
  } else if (gov.openRequests.length === 1) {
    originKey = sha256Hex(gov.openRequests[0]).slice(0, 16);
  } else {
    originKey = 'standalone';
  }

  const identityDir = resolveProjectPaths(projectRoot, feature).featureRoot;
  const workKey = `direct:${feature}:${originKey}:${parsedEv.step}:${sha256Hex(canonicalJson({
    change: parsedEv.changeFingerprint,
  })).slice(0, 16)}`;
  const legacyReqCandidates = [...new Set([canonicalReqRel, null])];
  const aliases = legacyReqCandidates.map(rf => `direct:${feature}:${parsedEv.step}:${sha256Hex(canonicalJson({
    request_file: rf,
    change: parsedEv.changeFingerprint,
  })).slice(0, 16)}`);

  const stampAnchor = reqDoc?.created_at ?? reqDoc?.intake_context?.user?.at ?? reqDoc?.intake_context?.user?.timestamp ?? parsedEv.originTimestamp ?? null;
  const pendingPath = path.join(identityDir, 'AR', 'story-src', 'usage-pending.json');
  const legacyJournalPath = path.join(identityDir, 'AR', 'story-src', 'usage-settlements.json');
  let res;
  try {
    res = recordUsage(null, 'finalize', {
      projectRoot,
      feature,
      identityDir,
      pendingPath,
      legacyJournalPath,
      activities: [{
        id: workKey,
        aliases,
        step: parsedEv.step,
        spent: parsedEv.spent,
        timing_gap: parsedEv.timingGap,
        completed_at: parsedEv.completedAt,
      }],
      actor,
      stampAnchor,
      candidatePaths,
      scopeCovered: false,
    });
  } catch (err) {
    if (err instanceof UsageError && err.reason === 'missing_origin_timestamp') {
      return { ok: false, recorded: false, changed: false, reason: 'missing_origin_timestamp', message: err.message };
    }
    throw err;
  }
  return {
    ...res,
    mode: 'direct_micro_edit',
    producer: parsedEv.producer,
    evidence: path.relative(projectRoot, evAbs).split(path.sep).join('/'),
  };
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
