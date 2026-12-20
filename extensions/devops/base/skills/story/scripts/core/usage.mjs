#!/usr/bin/env node
import * as fs from 'node:fs';
import * as path from 'node:path';
import { fileURLToPath } from 'node:url';
import { resolveAuthorizedPath, canonicalJson, sha256Hex, resolveProjectPaths } from '../../../../hooks/shared/paths.mjs';
import { parseYaml } from '../../../../hooks/shared/yaml.mjs';
import { readManagedRunState } from '../../../../hooks/shared/framework-access.mjs';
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

// 原更新记录保留此次增量对应的账本轮次。写后读回中断时，重收同一成果不累加。
export function recordUsage(request, activity, outcome) {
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

// ─── S14：受管运行、直接交稿与主会话直改的当次结算 ─────────────────────────────────────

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

const ROLE_TO_STEP = new Map([
  ['component-design', 'design'],
  ['design-author', 'design'],
  ['blueprint-author', 'design'],
  ['design-publication-author', 'story'],
  ['work-unit-author', 'coding'],
  ['coding', 'coding'],
  ['design-challenger', 'review'],
  ['work-unit-verifier', 'review'],
  ['design-publication-verifier', 'review'],
  ['review', 'review'],
  ['ut', 'ut'],
  ['work-unit-ut', 'ut'],
  ['testing', 'testing'],
  ['work-unit-testing', 'testing'],
]);

function mapRoleToStep(role, phase = null) {
  const r = String(role ?? '').trim().toLowerCase();
  const p = String(phase ?? '').trim().toLowerCase();
  if (ROLE_TO_STEP.has(r)) return ROLE_TO_STEP.get(r);
  if (ROLE_TO_STEP.has(p)) return ROLE_TO_STEP.get(p);
  return null;
}

/**
 * 从原生 events 列表提取配对的 agent_invoke_start / agent_invoke_end 活动（按 invoke_id 去重）。
 * 不从用户消息猜起点；缺起点保完成行并标记 timing_gap；不平分单区间。
 */
function extractInvocationsFromEvents(events = []) {
  const starts = new Map();
  const ends = new Map();
  for (const ev of events ?? []) {
    if (!ev || typeof ev !== 'object') continue;
    const type = String(ev.type ?? ev.event ?? '').trim();
    const invokeId = String(ev.invoke_id ?? ev.invokeId ?? '').trim();
    if (!invokeId) continue;
    const ts = toMoment(ev.ts ?? ev.timestamp ?? ev.at);
    const role = ev.role ?? ev.agent_role ?? ev.phase ?? null;
    const phase = ev.phase ?? null;
    if (type === 'agent_invoke_start') {
      if (!starts.has(invokeId)) starts.set(invokeId, { ts, role, phase });
    } else if (type === 'agent_invoke_end') {
      ends.set(invokeId, {
        ts,
        role: role ?? starts.get(invokeId)?.role ?? null,
        phase: phase ?? starts.get(invokeId)?.phase ?? null,
        ok: ev.ok !== false && ev.status !== 'failed' && ev.status !== 'error' && ev.status !== 'waiting',
      });
    }
  }
  const activities = [];
  for (const [invokeId, end] of ends.entries()) {
    if (!end.ok) continue;
    const step = mapRoleToStep(end.role, end.phase);
    if (!step) continue;
    const start = starts.get(invokeId);
    let spent = null;
    let timingGap = null;
    if (start?.ts && end.ts && end.ts >= start.ts) {
      spent = Math.round((end.ts - start.ts) / 1000);
    } else {
      timingGap = `${step}（${invokeId}）缺有效起止事件，保留完成行而不猜测或填零`;
    }
    activities.push({
      id: `invoke:${invokeId}`,
      step,
      spent,
      timing_gap: timingGap,
      completed_at: end.ts?.toISOString() ?? null,
    });
  }
  return activities;
}

function readSettlementJournal(journalPath) {
  if (!fs.existsSync(journalPath)) return { schema: 1, key: null, settled: {}, pending: null };
  try {
    const doc = JSON.parse(fs.readFileSync(journalPath, 'utf8'));
    if (doc && typeof doc === 'object' && doc.schema === 1 && doc.settled && typeof doc.settled === 'object') {
      return doc;
    }
  } catch {}
  throw new UsageError(`结算记录损坏：${journalPath}，请先核实原件`);
}

function applySettledActivities({
  projectRoot, feature, identityDir, journalPath, activities, actor, stampAnchor = null, candidatePaths = [],
}) {
  const conflict = checkCandidateConflict(projectRoot, candidatePaths);
  if (conflict) {
    return { ok: false, recorded: false, changed: false, reason: 'candidate_conflict', message: conflict };
  }
  const file = resolveAuthorizedPath(projectRoot, [projectRoot], recordPath(projectRoot));
  return withLock(file, () => {
    const journal = readSettlementJournal(journalPath);
    const { data } = snapshot(file);
    fs.mkdirSync(identityDir, { recursive: true });
    const identity = resolveAuthorizedPath(projectRoot, [projectRoot], path.join(identityDir, CONTRACT.identity_file));
    if (!fs.existsSync(identity)) {
      if (journal.key) throw new UsageError('原结算身份 .usage-id 遗失，请按原记录恢复');
      const anchor = toMoment(stampAnchor) ?? new Date();
      fs.writeFileSync(identity, anchor.toISOString().replace(/[-:]/g, '') + '\n', { flag: 'wx' });
    }
    const stamp = fs.readFileSync(identity, 'utf8').trim();
    if (!STAMP_RE.test(stamp)) throw new UsageError('本单 .usage-id 损坏，请恢复原始身份');
    const key = `${feature}-${stamp}`;
    if (journal.key && journal.key !== key) throw new UsageError('与本单已结算身份不符');
    journal.key = key;

    // 1) 若存在上次未完成写后确认的 pending，先按 before / after 恢复
    const warnings = [];
    const timingGaps = [];
    if (journal.pending) {
      const curNode = data.requirements[key] ?? null;
      if (curNode && canonicalJson(curNode.steps) === canonicalJson(journal.pending.after_steps)) {
        for (const row of journal.pending.items) journal.settled[row.id] = { step: row.step, spent: row.spent };
        journal.pending = null;
        writeJsonAtomic(journalPath, journal);
      } else if ((!curNode && !journal.pending.had_node)
        || (curNode && canonicalJson(curNode.steps) === canonicalJson(journal.pending.before_steps))) {
        // 写盘未落地，清除 pending 以便本次正常重算写入
        journal.pending = null;
        writeJsonAtomic(journalPath, journal);
      } else {
        throw new UsageError('账本在写后恢复前出现第三值，保留现场，请核原账');
      }
    }

    // 2) 去重过滤本次新增活动
    const seenInBatch = new Set();
    const added = [];
    const reused = [];
    for (const act of activities) {
      if (!STEPS.includes(act.step) || act.step === UPDATE) continue;
      if (seenInBatch.has(act.id)) continue;
      seenInBatch.add(act.id);
      if (Object.hasOwn(journal.settled, act.id)) {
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

    for (const act of added) {
      const prior = node.steps[act.step] ?? {};
      const next = { ...prior };
      if (Number.isInteger(act.spent) && act.spent >= 0) {
        next.spent = (prior.spent ?? 0) + act.spent;
      }
      node.steps[act.step] = next;
    }

    const envInfo = readEnvironmentVersions(projectRoot, actor);
    warnings.push(...envInfo.gaps);
    if (!envInfo.agent || !envInfo.model) warnings.push('本次执行者或模型未获确证');
    Object.assign(node, {
      ext: envInfo.ext,
      fw: envInfo.fw,
      agent: envInfo.agent,
      model: envInfo.model,
    });

    const afterSteps = JSON.parse(JSON.stringify(node.steps));
    journal.pending = {
      had_node: hadNode,
      before_steps: beforeSteps,
      after_steps: afterSteps,
      items: added.map(a => ({ id: a.id, step: a.step, spent: a.spent })),
    };
    writeJsonAtomic(journalPath, journal);

    parseUsage(Buffer.from(JSON.stringify(data)), file);
    writeJsonAtomic(file, data);
    if (canonicalJson(loadUsage(file)) !== canonicalJson(data)) {
      throw new UsageError('账本替换后读回不一致');
    }

    for (const act of added) journal.settled[act.id] = { step: act.step, spent: act.spent };
    journal.pending = null;
    writeJsonAtomic(journalPath, journal);

    return {
      ok: true,
      recorded: true,
      changed: true,
      key,
      added: added.map(a => ({ id: a.id, step: a.step, ...(Number.isInteger(a.spent) ? { spent: a.spent } : {}) })),
      reused,
      timing_gaps: timingGaps,
      warnings,
      steps: afterSteps,
    };
  });
}

function finalizeManagedGoal(projectRoot, feature, runId, options) {
  const state = readManagedRunState(projectRoot, { feature, runId });
  if (state.verification_only) {
    return { ok: false, recorded: false, changed: false, reason: 'verification_only', message: '纯验证运行不计作开发完成，零写入' };
  }
  const eventActivities = extractInvocationsFromEvents(state.events ?? []);
  const activities = [...eventActivities];
  const candidatePaths = [...(options.candidates ?? [])];

  if (state.kind === 'initial_design_delivery') {
    // 若父层未完（如 waiting 零退出或末 CU 通过但组合未过），绝不冒认整单；仅结清已可证明的单个活动
    const ownedActivities = [];
    for (const [cuFeature, cuRunId] of Object.entries(state.owned_runs ?? {})) {
      try {
        const cuState = readManagedRunState(projectRoot, { feature: cuFeature, runId: cuRunId });
        if (!cuState.verification_only && cuState.complete) {
          ownedActivities.push(...extractInvocationsFromEvents(cuState.events ?? []));
          if (!ownedActivities.some(a => a.step === 'coding')) {
            ownedActivities.push({
              id: `cu:${cuFeature}:${cuRunId}:coding`,
              step: 'coding',
              spent: null,
              timing_gap: `子单元 ${cuFeature} 缺起止调用事件，保留 coding 完成行而不填零`,
            });
          }
        }
      } catch {}
    }
    activities.push(...ownedActivities);
    if (!state.complete && !activities.length) {
      return {
        ok: false,
        recorded: false,
        changed: false,
        reason: 'run_not_completed',
        status: state.status,
        stage: state.stage,
        message: `受管运行 ${state.run_id} 尚未完成（status=${state.status}，stage=${state.stage}），无已证明活动可记账`,
      };
    }
    const paths = resolveProjectPaths(projectRoot, state.feature);
    const journalPath = path.join(paths.srcDir, 'usage-settlements.json');
    const res = applySettledActivities({
      projectRoot,
      feature: state.feature,
      identityDir: paths.featureRoot,
      journalPath,
      activities,
      actor: options.actor,
      candidatePaths,
    });
    return { ...res, mode: 'managed_goal', run_id: state.run_id, parent_complete: state.complete === true, status: state.status, stage: state.stage };
  }

  // 普通 goal_run
  if (!state.complete) {
    return {
      ok: false,
      recorded: false,
      changed: false,
      reason: 'run_not_completed',
      status: state.status,
      message: `受管运行 ${state.run_id} 未达正式完成（status=${state.status}），零写入`,
    };
  }
  if (!activities.length) {
    activities.push({
      id: `goal:${state.feature}:${state.run_id}:coding`,
      step: 'coding',
      spent: null,
      timing_gap: `运行 ${state.run_id} 缺配对 agent_invoke 事件，保留 coding 完成行而不填零`,
    });
  }
  const paths = resolveProjectPaths(projectRoot, state.feature);
  const journalPath = path.join(paths.srcDir, 'usage-settlements.json');
  const res = applySettledActivities({
    projectRoot,
    feature: state.feature,
    identityDir: paths.featureRoot,
    journalPath,
    activities,
    actor: options.actor,
    candidatePaths,
  });
  return { ...res, mode: 'managed_goal', run_id: state.run_id, parent_complete: true, status: state.status };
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
  if (!draft?.document?.sha256) {
    return { ok: false, recorded: false, changed: false, reason: 'missing_draft', message: '缺少已核业务稿草稿事实，不记账' };
  }
  const feature = state.blueprint_id || options.feature;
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
  if (state.publication_doc?.basis?.kind && state.publication_doc.basis.kind !== 'trivial' && state.publication_doc.basis.design?.sha256) {
    activities.push({
      id: `design:${state.publication_doc.basis.design.sha256}`,
      step: 'design',
      spent: null,
      timing_gap: '正式设计缺少独立起止事件，保留 design 完成行而不填零',
    });
  }
  const candidatePaths = [
    ...(options.candidates ?? []),
    ...(Array.isArray(reqDoc?.intake_context?.targets) ? reqDoc.intake_context.targets : []),
  ];
  const outputRootRel = state.publication_doc?.output_root ?? state.publication?.output_root ?? null;
  const baseDir = outputRootRel
    ? resolveAuthorizedPath(projectRoot, [projectRoot], path.resolve(projectRoot, outputRootRel))
    : path.dirname(reqAbs);
  const journalPath = path.join(baseDir, 'AR', 'story-src', 'usage-settlements.json');
  const res = applySettledActivities({
    projectRoot,
    feature,
    identityDir: baseDir,
    journalPath,
    activities,
    actor: options.actor,
    candidatePaths,
  });
  return { ...res, mode: 'direct_publication', request_file: state.request_file };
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
  const evSha = sha256Hex(rawBytes);

  let feature = featureArg || null;
  let identityDir = null;
  const candidatePaths = [...candidates];
  if (requestFile) {
    const reqAbs = resolveAuthorizedPath(projectRoot, [projectRoot], path.resolve(projectRoot, requestFile));
    if (!fs.existsSync(reqAbs) || !fs.statSync(reqAbs).isFile()) {
      return { ok: false, recorded: false, changed: false, reason: 'request_missing', message: `原受理文件缺失：${requestFile}` };
    }
    const reqDoc = JSON.parse(fs.readFileSync(reqAbs, 'utf8'));
    feature = feature || reqDoc.design_target?.blueprint_id || reqDoc.blueprint?.blueprint_id || reqDoc.external_source?.locator || null;
    identityDir = path.dirname(reqAbs);
    for (const t of reqDoc?.intake_context?.targets ?? reqDoc?.targets ?? []) {
      if (typeof t === 'string') candidatePaths.push(t);
    }
  }
  if (!feature) {
    return { ok: false, recorded: false, changed: false, reason: 'missing_identity', message: '直接微改结算需要可核原主体（--request-file 或 --feature）' };
  }
  if (!identityDir) {
    identityDir = resolveProjectPaths(projectRoot, feature).featureRoot;
  }

  let evDoc = null;
  try { evDoc = JSON.parse(rawBytes.toString('utf8')); } catch { evDoc = null; }
  if (evDoc && typeof evDoc === 'object') {
    if (evDoc.ok === false || ['failed', 'waiting', 'error'].includes(evDoc.status) || evDoc.verification_only === true) {
      return { ok: false, recorded: false, changed: false, reason: 'evidence_not_completed', message: '检查结果未通过或仅为纯验证，不记完成' };
    }
    for (const t of evDoc.targets ?? evDoc.target_files ?? evDoc.candidates ?? []) {
      if (typeof t === 'string') candidatePaths.push(t);
    }
  }

  // 只从真实配对工具事件取时长，绝不拿用户受理时间当开工
  let spent = null;
  let timingGap = null;
  if (evDoc && typeof evDoc === 'object') {
    if (Array.isArray(evDoc.events)) {
      const starts = new Map();
      let total = 0;
      let pairedCount = 0;
      for (const e of evDoc.events) {
        const id = String(e?.id ?? e?.tool_id ?? 'default');
        const ts = toMoment(e?.ts ?? e?.timestamp ?? e?.at);
        if (e?.type === 'tool_start' && ts) starts.set(id, ts);
        else if (e?.type === 'tool_end' && ts && starts.has(id) && ts >= starts.get(id)) {
          total += Math.round((ts - starts.get(id)) / 1000);
          pairedCount += 1;
          starts.delete(id);
        }
      }
      if (pairedCount > 0) spent = total;
      else timingGap = '直接微改原件缺少配对工具起止事件，保留 coding 完成行而不从用户消息猜起点';
    } else if (evDoc.tool_started_at && evDoc.tool_ended_at) {
      const s = toMoment(evDoc.tool_started_at), e = toMoment(evDoc.tool_ended_at);
      if (s && e && e >= s) spent = Math.round((e - s) / 1000);
      else timingGap = '直接微改起止时间无效，保留 coding 完成行而不填零';
    } else {
      timingGap = '直接微改仅有完成原件而无开工工具事件，保留 coding 完成行并报告计时缺口';
    }
  } else {
    timingGap = '直接微改原件为纯文本检查结果，保留 coding 完成行并报告计时缺口';
  }

  const workKey = (evDoc && typeof evDoc.work_id === 'string' && evDoc.work_id.trim())
    ? `direct:${evDoc.work_id.trim()}`
    : `direct:${evSha}`;
  const journalPath = path.join(identityDir, 'AR', 'story-src', 'usage-settlements.json');
  const res = applySettledActivities({
    projectRoot,
    feature,
    identityDir,
    journalPath,
    activities: [{ id: workKey, step: 'coding', spent, timing_gap: timingGap }],
    actor,
    candidatePaths,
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
