#!/usr/bin/env node
import * as fs from 'node:fs';
import * as path from 'node:path';
import { fileURLToPath } from 'node:url';
import { resolveAuthorizedPath, canonicalJson, sha256Hex } from '../../../../hooks/shared/paths.mjs';
import { resolveProjectPaths } from '../../../../hooks/shared/feature-paths.mjs';
import { parseYaml } from '../../../../hooks/shared/yaml.mjs';
import { findRequests, readActivities, readDelivery } from '../../../../hooks/shared/framework-access.mjs';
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

class UsageError extends Error {}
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

function resolveIdentityKey(projectRoot, allowedRoots, identityDir, feature, { stampAnchor = null, existingKey = null, formerDir = null } = {}) {
  const identity = resolveAuthorizedPath(projectRoot, allowedRoots, path.join(identityDir, CONTRACT.identity_file));
  const former = formerDir && path.resolve(formerDir) !== path.resolve(identityDir) ? path.join(formerDir, CONTRACT.identity_file) : null;
  // 直办曾把身份放在输出根：主体根还没有时沿用原时刻，需求行不变
  if (!fs.existsSync(identity) && former && fs.existsSync(former)) {
    fs.mkdirSync(identityDir, { recursive: true });
    fs.copyFileSync(former, identity, fs.constants.COPYFILE_EXCL);
  }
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
  return { key };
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
    if (!record.usage && !Object.keys(record.ownedAfter ?? {}).length && !Object.values(record.applied ?? {}).some(w => w.confirmed)) {
      return { recorded: false, changed: false, reason: 'no_change', message: '本轮没有改动任何稿件、图或附件，不记轮次' };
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

/** 一段起止里去掉与 `masks` 重叠的部分，返回剩下的毫秒数。 */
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
    formerDir = null,
    siblings = new Set(),
  } = outcome;

  const conflict = checkCandidateConflict(projectRoot, candidatePaths);
  if (conflict) {
    return { ok: false, recorded: false, changed: false, reason: 'candidate_conflict', message: conflict };
  }

  const file = resolveAuthorizedPath(projectRoot, [projectRoot], recordPath(projectRoot));
  return withLock(file, () => {
    const marker = readPendingMarker(pendingPath, legacyJournalPath);
    const { data } = snapshot(file);
    const { key } = resolveIdentityKey(projectRoot, [projectRoot], identityDir, feature, {
      stampAnchor,
      existingKey: marker.key ?? null,
      formerDir,
    });
    marker.key = key;
    if (formerDir && path.resolve(formerDir) !== path.resolve(identityDir)) {
      const old = readPendingMarker(path.join(formerDir, 'AR', 'story-src', 'usage-pending.json'), path.join(formerDir, 'AR', 'story-src', 'usage-settlements.json'));
      // 旧目录里写完账却没来得及确认的那一批也算记过
      const landed = old.pending && canonicalJson(data.requirements[old.key]?.steps ?? null) === canonicalJson(old.pending.after_steps) ? old.pending.new_ids ?? [] : [];
      marker.confirmed_ids = [...new Set([...marker.confirmed_ids, ...old.confirmed_ids, ...landed])];
    }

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

    // 2) 查重：先比自己的键，再比以前可能用过的旧键。旧键只说明同一份成果记过一行，是不是这一次要有凭据
    const seenInBatch = new Set(), added = [], reused = [], unverified = [], learned = [];
    for (const act of activities) {
      if (!act || !STEPS.includes(act.step) || act.step === UPDATE || seenInBatch.has(act.id)) continue;
      seenInBatch.add(act.id);
      if ((act.same ?? [act.id]).some(id => confirmedSet.has(id))) { reused.push({ id: act.id, step: act.step }); if (!confirmedSet.has(act.id)) learned.push(act.id); continue; }
      const former = (act.former ?? []).find(id => confirmedSet.has(id));
      // 宿主把没有调用号的那一行和这一条并列给出，是它自己认定的两次
      if (former && !siblings.has(former)) {
        unverified.push({ id: act.id, former, step: act.step, started_at: act.started_at ?? null, ended_at: act.completed_at ?? null,
          reason: '可能是当时那次后来补上了调用号，也可能是另一次。同一旧行下的几条里至多一条是当时记过的' });
        continue;
      }
      if (act.timing_gap) timingGaps.push(act.timing_gap);
      added.push(act);
    }
    if (learned.length) {
      learned.forEach(id => confirmedSet.add(id));
      marker.confirmed_ids = [...confirmedSet];
      writeJsonAtomic(pendingPath, marker);
    }
    const doubts = unverified.length ? { unverified } : {};

    if (!added.length) {
      return {
        ok: true,
        recorded: true,
        changed: false,
        key,
        added: [],
        reused,
        ...doubts,
        timing_gaps: timingGaps,
        warnings,
      };
    }

    const hadNode = Object.hasOwn(data.requirements, key);
    const node = data.requirements[key] ??= { ext: null, fw: null, agent: null, model: null, steps: {} };
    const beforeSteps = JSON.parse(JSON.stringify(node.steps));

    const applied = added;
    for (const act of applied) {
      const next = node.steps[act.step] ??= {};
      if (Number.isInteger(act.spent) && act.spent >= 0) next.spent = (next.spent ?? 0) + act.spent;
    }

    const batchMoments = applied.map(a => toMoment(a.completed_at)).filter(Boolean);
    const latestBatchMoment = batchMoments.length
      ? new Date(Math.max(...batchMoments.map(d => d.getTime())))
      : null;
    const latestBatchIso = latestBatchMoment ? latestBatchMoment.toISOString() : null;
    const prevMoment = toMoment(marker.last_completed_at);
    const isOlderBackfill = Boolean(latestBatchMoment && prevMoment && latestBatchMoment < prevMoment);

    // 执行者、模型和版本都取自活动本身，取不到就是未知，不用当前安装的版本代替
    if (!actor?.agent || !actor?.model) warnings.push('本次执行者或模型未获确证');
    if (!actor?.ext || !actor?.fw) warnings.push('活动没有给出当时的扩展或框架版本');
    mergeNodeIdentity(node, actor, { isOlderBackfill });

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
      ...doubts,
      timing_gaps: timingGaps,
      warnings,
      steps: afterSteps,
    };
  });
}

const notRecorded = (reason, message, extra = {}) => ({ ok: false, status: 'not_recorded', recorded: false, changed: false, reason, message, ...extra });
const sha16 = value => sha256Hex(canonicalJson(value)).slice(0, 16);

/** 起止之差。工具再扣掉同一运行里父调用的区间，全部重叠时不给第二笔时长。缺起点或终点就是未知，不填零。 */
function timingOf(act, parents) {
  const start = toMoment(act.started_at), end = toMoment(act.ended_at), completed_at = end?.toISOString() ?? null;
  if (!start || !end || end < start) return { spent: null, completed_at, started_at: act.started_at ?? null, timing_gap: act.timing_gap ?? `${act.role} 缺完整的起止时间，时长未取得` };
  const masks = act.role === 'tool' ? parents.filter(p => p.run_id === act.run_id).map(p => ({ startMs: p.start_ms, endMs: p.end_ms })) : [];
  const ms = subtractIntervals(start.getTime(), end.getTime(), masks);
  return ms > 0 || end - start === 0 ? { spent: Math.round(ms / 1000), completed_at, started_at: act.started_at, timing_gap: null }
    : { spent: null, completed_at, started_at: act.started_at, timing_gap: `${act.operation} 已含在同时进行的调用时长里，不另计` };
}

/**
 * 直接微改的键只取回件里的事实：同一处改动结果，不论用报告还是用原请求查都是同一个。
 * `same` 列出旧版可能用过的写法：检查范围当改动、另一种编码、报告阶段当步骤、当时还没认出原请求。
 */
function directKeys(root, feature, data) {
  const files = data.report?.changed_files ?? [];
  if (!files.length) return null;
  const digestOf = (rows, objects) => { const pairs = [...new Map(rows.map(r => [r.path, r.sha256 ?? null]))].sort((a, b) => (a[0] < b[0] ? -1 : 1)); return sha256Hex(JSON.stringify(objects ? pairs.map(([p, sha256]) => ({ path: p, sha256 })) : pairs)); };
  const key = (step, request_file, change) => `direct:${feature}:${step}:${sha16({ request_file, change })}`;
  const onDisk = p => { const f = path.join(root, p); return { path: p, sha256: fs.statSync(f, { throwIfNoEntry: false })?.isFile() ? sha256Hex(fs.readFileSync(f)) : null }; };
  const own = key('coding', data.request_file ?? null, digestOf(files, false)), same = new Set([own]);
  for (const rows of [files, (data.candidate_inputs ?? []).map(onDisk)]) for (const objects of [false, true]) {
    for (const step of ['coding', 'review', 'ut', 'testing']) for (const request of [data.request_file ?? null, null]) same.add(key(step, request, digestOf(rows, objects)));
  }
  return { id: own, same: [...same], fingerprint: digestOf(files, false) };
}

/** 一条已采信活动在账本里的步骤和身份键。`former` 是它以前可能用过、但不能证明就是这一次的旧键。返回 null 表示缺身份，不生成。 */
function identify(root, feature, act, data) {
  const { role, run_id: run, invoke_id: call, subject_ref: subject } = act;
  const own = call ? `invoke:${run ? `${run}:` : ''}${call}` : null;
  switch (role) {
    case 'design': {
      // 修订号或验收集合相同就是同一份设计，先直办后转运行也只算一次
      const direct = `design:${feature}:${subject}`;
      return { step: 'design', id: own ?? (run ? `design:${feature}:${run}` : direct), same: [own, direct].filter(Boolean), former: run ? [`design:${feature}:${run}`] : [] };
    }
    case 'design_review': return { step: 'review', id: own ?? `design-questioning:${feature}:${run}`, same: [own, call && `invoke:${call}`].filter(Boolean), former: call && run ? [`design-questioning:${feature}:${run}`] : [] };
    case 'work':
    case 'verify': {
      const step = role === 'work' ? 'coding' : 'review', plain = `${step}:${feature}:${run}:${subject}`;
      if (role === 'work' && !run) { const direct = directKeys(root, feature, data); return direct && { step, ...direct }; }
      return { step, id: own ?? plain, former: own ? [plain] : [] };
    }
    case 'publication_author': return { step: 'story', id: call ? `invoke:${call}` : `invoke:draft:${subject}`, same: call ? [`invoke:${call}`, own] : null, former: call ? [`invoke:draft:${subject}`] : [] };
    case 'publication_review': return call ? { step: 'review', id: `invoke:${call}`, same: [`invoke:${call}`, own] } : null;
    case 'tool': return call ? { step: act.operation, id: `tool:${run}:${act.operation}:${call}` } : null;
    default: return null;
  }
}

const UNPROVEN = {
  unrecorded: '本次改动的编码轮次与时长',
  unlock_condition: '宿主能公开给出这次改动的完成事实后，用同一命令补记',
};

/** 把宿主给出的已采信活动记进账本。请求、运行和微改共用。 */
function settle(root, data, { feature: named, candidates, actor }) {
  const feature = data.feature ?? named;
  if (!feature) return notRecorded('missing_identity', '这处改动没有归属的需求，请用 --feature 指明记在哪张单下');
  const owner = { run_id: data.run_id ?? null, request_file: data.request_file ?? null };
  if (data.verification_only) return notRecorded('verification_only', '只做核验的工作不计入开发，没有记账', owner);
  if (data.child_read_error) return notRecorded('child_runs_unreadable', `有子运行读不到（${data.child_read_error}），本次汇总整体不记`, owner);
  const rows = [], nameless = [], delivery = data.request_file ? readDelivery(root, data.request_file).data : null;
  // 只核收已有稿的请求没有施工，也没有人重写稿件；为核收做的独立审读照常记
  const receiving = delivery?.request.target === 'publication';
  for (const act of data.activities ?? []) {
    if (act.role === 'publication_receipt') continue;
    const id = identify(root, feature, act, data);
    if (!id || !STEPS.includes(id.step)) { nameless.push(`${act.role} 缺可核的身份，没有记`); continue; }
    if (act.role === 'work' && !act.run_id && act.subject_ref !== id.fingerprint) return notRecorded('activities_inconsistent', '宿主回件里改动文件与活动摘要对不上，没有记账', owner);
    rows.push({ ...id, ...timingOf(act, data.parent_intervals ?? []), actor: act.actor, ext: act.plugin_version, fw: act.framework_version });
  }
  const unproven = !receiving && !data.run_id && data.request_file && !(data.activities ?? []).some(a => a.role === 'work') ? { unrecorded_work: { reason: 'completion_evidence_unavailable', ...UNPROVEN } } : {};
  if (!rows.length) {
    if (receiving) return notRecorded('receipt_only', '这张请求只核收已有的稿，没有要记的开发或写稿工作', owner);
    return unproven.unrecorded_work ? notRecorded('completion_evidence_unavailable', '查得到原请求，但没有可采信的完成依据', { ...UNPROVEN, ...owner })
      : notRecorded('no_accepted_activities', `还没有已采信的工作可记${data.status ? `（${data.status}）` : ''}`, owner);
  }
  const paths = resolveProjectPaths(root, feature), last = rows.filter(r => r.completed_at).sort((a, b) => (a.completed_at < b.completed_at ? -1 : 1)).at(-1) ?? rows.at(-1);
  const first = Number.isFinite(data.first_start_ms) ? new Date(data.first_start_ms).toISOString() : null;
  const outputRoot = delivery?.output_root ?? null;
  const record = {
    projectRoot: root, feature, identityDir: paths.featureRoot, pendingPath: path.join(paths.srcDir, 'usage-pending.json'), legacyJournalPath: path.join(paths.srcDir, 'usage-settlements.json'),
    activities: rows, siblings: new Set(rows.map(r => r.id)), formerDir: outputRoot ? path.join(root, outputRoot) : null,
    actor: { agent: last.actor?.agent ?? data.actor?.agent ?? actor?.agent ?? null, model: last.actor?.model ?? data.actor?.model ?? actor?.model ?? null, ext: last.ext ?? null, fw: last.fw ?? null },
    stampAnchor: data.created_at ?? first ?? data.first_event_at ?? null, candidatePaths: [...candidates, ...(data.candidate_inputs ?? [])],
  };
  let res;
  try { res = recordUsage(null, 'finalize', record); }
  catch (error) { if (error.reason) return notRecorded(error.reason, error.message, owner); throw error; }
  return { ...res, ...owner, status: data.status, request_complete: data.complete ?? null, ...(nameless.length ? { missing_identity: nameless } : {}), ...unproven };
}

/**
 * 交回答复或提交之前结算一次。先定归属，再取证据，两样都只认宿主公开给出的结论；
 * 归属不明、证据不足时账本不动，写明哪一项没记、怎样补。
 */
export function finalizeUsage(projectRoot, options = {}) {
  const root = path.resolve(projectRoot);
  const { feature = null, runId = null, requestFile = null, direct = false, evidencePath = null, candidates = [], actor = null } = options;
  const from = (reply) => {
    if (reply.status === 'ok') return settle(root, reply.data, { feature, candidates, actor });
    const unowned = reply.status === 'unavailable' && (reply.issues ?? []).some(i => i.code === 'ownership_unverified');
    if (unowned || (reply.status === 'unavailable' && !evidencePath)) return notRecorded('ownership_unverified', reply.reason, { ...(reply.issues ? { issues: reply.issues } : {}), ...(reply.recovery ? { recovery: reply.recovery } : {}) });
    return notRecorded('completion_evidence_unavailable', reply.reason, UNPROVEN);
  };
  if (runId) return feature ? from(readActivities(root, { feature, run_id: runId })) : notRecorded('missing_feature', '按运行号结算要同时给 --feature');
  if (requestFile) return from(readActivities(root, { request_file: requestFile }));
  if (direct && !evidencePath) return notRecorded('missing_evidence', '直接微改要用 --evidence 给出正式编译或检查报告的位置');
  if (!feature) return direct ? from(readActivities(root, { report_file: evidencePath })) : notRecorded('missing_locator', 'usage --finalize 要给运行号、原请求、需求编号，或 --direct 加检查报告');
  const found = findRequests(root, { feature });
  if (found.status !== 'ok') return notRecorded('ownership_unverified', `查不清这件事归谁：${found.reason}`, found.recovery ? { recovery: found.recovery } : {});
  const rows = found.data.items;
  if (!direct) {
    if (rows.length > 1) return notRecorded('ambiguous_request', '有几张原请求都对得上，请用 --request-file 指明', { candidates: rows.map(r => r.request_file) });
    return rows.length ? from(readActivities(root, { request_file: rows[0].request_file })) : notRecorded('missing_evidence', '没有原请求。直接微改请加 --direct 和 --evidence <检查报告>');
  }
  for (const row of rows) {
    const owner = readDelivery(root, row.request_file);
    if (owner.status !== 'ok') return notRecorded('ownership_unverified', `查不清这件事归谁：${owner.reason}`, { request_file: row.request_file });
    if (owner.data.owner_run && owner.data.request.complete === false) {
      return notRecorded('owned_by_request', '这张单有受管任务还在办，由那次运行结算，不另记一笔', { request_file: row.request_file, owner_run: owner.data.owner_run, next_action: owner.data.request.next_action });
    }
  }
  const reply = readActivities(root, { report_file: evidencePath });
  if (reply.status === 'ok' && reply.data.run_id) return notRecorded('owned_by_request', '这处改动已归某次运行，由那次运行结算，不另记一笔', { request_file: reply.data.request_file, owner_run: { feature: reply.data.feature, run_id: reply.data.run_id } });
  return from(reply);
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
