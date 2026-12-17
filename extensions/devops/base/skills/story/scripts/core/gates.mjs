/** Human confirmation gates, Q&A (`state.json`), 4-state `operation_outcomes`, Maison feedback & interactive questioning/admission bridge, and `flowProblems`. */
import * as fs from 'node:fs';
import * as path from 'node:path';
import { fileURLToPath } from 'node:url';
import { loadNative, readBlueprint, sourcesForBlueprintCandidate } from '../../../../hooks/shared/framework-access.mjs';
import { blueprintKnowledge } from '../../../../hooks/shared/knowledge-application.mjs';
import { designStatPoints } from '../../../../hooks/shared/stat-points.mjs';
import { baseRoot, featureRoot as resolveFeatureRoot, readJsonOrNull, relDisplay } from '../../../../hooks/shared/paths.mjs';
import { atomicWriteJson, canonicalJson, computeMaterialBasisFromDoc, loadStateForFeature, resolveProjectPaths, sha256Hex } from './next-driver.mjs';
import { evaluateMaterialReadiness, readManifest } from './materials.mjs';
import { resolveBlueprintQuestioningState } from './review.mjs';

const HERE = path.dirname(fileURLToPath(import.meta.url));
const CONTRACT_FILE = path.join(HERE, '..', '..', 'contracts', 'story-chapters.json');
const KA_SCHEMA_FILE = path.join(HERE, '..', '..', 'contracts', 'knowledge-application.schema.json');
const OUTCOME_KINDS = ['success', 'rejected', 'partial_side_effect', 'unknown_timeout'];

export class GateError extends Error {}

export const posix = p => String(p ?? '').split(path.sep).join('/');
export const nowIso = () => new Date().toISOString().replace(/\.\d{3}Z$/, 'Z');
export const readJsonStrict = (f, l) => { try { return JSON.parse(fs.readFileSync(f, 'utf-8').replace(/^\uFEFF/, '')); } catch (e) { throw new GateError(`${l} 读不出或非法 JSON（${e.message}）`); } };
const fileDigest = p => (fs.existsSync(p) && fs.statSync(p).isFile() ? sha256Hex(fs.readFileSync(p)) : null);

export function loadStateSafe(projectRoot, feature, featureDir) {
  const paths = resolveProjectPaths(projectRoot, feature);
  if (featureDir) {
    paths.statePath = path.join(featureDir, 'AR', 'story-src', 'state.json');
    paths.legacyFlowPath = path.join(featureDir, 'AR', 'story-src', 'story-flow.json');
    paths.stateRel = relDisplay(paths.root, paths.statePath);
    paths.legacyFlowRel = relDisplay(paths.root, paths.legacyFlowPath);
  }
  const res = loadStateForFeature(paths);
  if (!res.ok) throw new GateError(`${res.error?.path ?? 'AR/story-src/state.json'}：${res.error?.observed || res.error?.rule || 'state.json 无法读取'}${res.error?.action ? `（${res.error.action}）` : ''}`);
  return res.state ?? { schema: 1, feature, answers: [], reviews: [] };
}

function loadContractRules() {
  const c = readJsonStrict(CONTRACT_FILE, '章节合同 contracts/story-chapters.json');
  const opts = (c?.gates?.material_scope?.options ?? []).filter(o => o?.key);
  if (!Number.isInteger(c?.flow?.schema) || !Array.isArray(c?.flow?.gates) || !opts.length) throw new GateError('章节合同缺少 flow 或 gates.material_scope.options');
  return { schema: c.flow.schema, gates: new Set(c.flow.gates), options: opts, optionKeys: new Set(opts.map(o => o.key)) };
}

export function computeMaterialBasis(featureDir) {
  return computeMaterialBasisFromDoc(readJsonOrNull(path.join(featureDir, 'AR', 'story-src', 'materials.json')));
}

export function prepareMaterialGate(projectRoot, feature, { missing = [], why = '', featureDir: explicitDir = null, preloaded = null } = {}) {
  const featureDir = explicitDir ? path.resolve(explicitDir) : resolveFeatureRoot(projectRoot, feature);
  const { options } = loadContractRules();
  const mat = preloaded?.mat ?? readJsonOrNull(path.join(featureDir, 'AR', 'story-src', 'materials.json'));
  const basis = preloaded?.basis ?? computeMaterialBasisFromDoc(mat);
  if (!basis) throw new GateError('尚未生成 AR/story-src/materials.json，先执行 import');
  const st = preloaded?.state ? structuredClone(preloaded.state) : loadStateSafe(projectRoot, feature, featureDir);
  const paths = { ...resolveProjectPaths(projectRoot, feature), materialsPath: path.join(featureDir, 'AR', 'story-src', 'materials.json'), statePath: path.join(featureDir, 'AR', 'story-src', 'state.json') };
  const gs = evaluateMaterialReadiness(paths, st, mat);
  if (gs.confirmed) return { ok: true, pending: false, gate: st.gate, basis };
  if (gs.pendingSupplement) return { ok: true, pending: false, pending_supplement: true, gate: st.gate, basis };
  if (st.pending_question?.id?.startsWith('materials-') && st.pending_question.basis === basis) return { ok: true, pending: true, question: st.pending_question, basis };
  const nums = [...(st.answers ?? []), st.pending_question].map(x => Number(/^materials-(\d+)$/.exec(x?.id ?? '')?.[1] ?? 0));
  const nextId = `materials-${Math.max(0, ...nums) + 1}`;
  const recOpt = missing.length ? (options.find(o => o.request)?.key ?? options[0].key) : (options.find(o => !o.request)?.key ?? options.at(-1).key);
  st.pending_question = {
    id: nextId, basis,
    question: missing.length ? `待确认材料（${why || '存在缺口'}；缺失：${missing.join('、')}）：${options.map(o => `${o.key}=${o.label}`).join(' / ')}`
      : `材料已导入并盘点完成，请确认：${options.map(o => `${o.key}=${o.label}`).join(' / ')}`,
    options: options.map(o => ({ key: o.key, label: o.label })), recommended: recOpt, created_at: nowIso(),
  };
  if (st.gate && st.gate.basis !== basis) delete st.gate;
  atomicWriteJson(path.join(featureDir, 'AR', 'story-src', 'state.json'), st);
  return { ok: true, pending: true, question: st.pending_question, basis };
}

export function decide(projectRoot, feature, input, { featureDir: explicitDir = null } = {}) {
  const featureDir = explicitDir ? path.resolve(explicitDir) : resolveFeatureRoot(projectRoot, feature);
  const payload = typeof input === 'string' ? readJsonStrict(path.resolve(projectRoot, input), input) : input;
  const id = String(payload?.id ?? '').trim(), basis = String(payload?.basis ?? '').trim(), choice = String(payload?.choice ?? '').trim(), reply = String(payload?.reply ?? '').trim();
  if (!id || !basis || !reply) throw new GateError('decide 必须提供非空 id、basis 与逐字 reply');
  const { optionKeys, options } = loadContractRules(), st = loadStateSafe(projectRoot, feature, featureDir);
  st.answers = Array.isArray(st.answers) ? st.answers : [];
  const curBasis = id.startsWith('materials') ? computeMaterialBasis(featureDir)
    : id.startsWith('update-materials') ? (st.update?.inputs_basis ?? st.pending_question?.basis)
      : st.pending_question?.basis;
  const dup = st.answers.find(a => a.id === id && a.basis === basis && a.choice === choice && a.reply === reply);
  const dupValid = Boolean(dup)
    && (!id.startsWith('materials') || (curBasis && basis === curBasis))
    && (!id.startsWith('update-base') || (st.update?.open?.id && dup.round_id === st.update.open.id));
  if (dupValid) {
    return { ok: true, idempotent: true, answer: dup, gate: st.gate ?? null, ...(st.update ? { update: st.update } : {}) };
  }
  if (!curBasis || basis !== curBasis) throw new GateError(`问答基线不匹配（传入 ${basis}，当前 ${curBasis ?? '无'}）`);
  const pq = st.pending_question;
  if (!pq || pq.id !== id || pq.basis !== basis) throw new GateError(`问答未签发或已失效：传入 id=${id}（当前待答：${pq?.id ?? '无'}）`);
  if (id.startsWith('update-base') || pq.kind === 'base_confirmation') {
    if (!st.update?.open?.id || st.update.open.id !== pq.round_id) {
      throw new GateError(`共同底稿确认已失效：问题归属更新轮次 ${pq.round_id ?? '缺失'}，当前活动轮为 ${st.update?.open?.id ?? '无'}`);
    }
    const allowed = Array.isArray(pq.options) ? pq.options : [];
    const okChoice = allowed.some(o => (o.key ?? o) === choice);
    if (!okChoice) throw new GateError(`非法选择「${choice}」（须从本轮候选引用或 none 中选择）`);
    const cand = (Array.isArray(pq.candidates) ? pq.candidates : []).find(c => c.ref === choice) ?? null;
    const record = {
      id, basis, stage: 'update', kind: 'base_confirmation',
      round_id: pq.round_id,
      input_path: pq.input_path ?? null,
      system_item: pq.system_item ?? null,
      batch: pq.batch ?? null,
      incoming_sha256: pq.incoming_sha256 ?? null,
      candidate_ref: choice,
      candidate_path: cand?.path ?? null,
      candidate_sha256: cand?.sha256 ?? null,
      question: pq.question ?? id,
      options: allowed.map(o => o.key ?? o),
      choice, reply, received_at: nowIso(),
    };
    st.answers.push(record);
    delete st.pending_question;
    atomicWriteJson(path.join(featureDir, 'AR', 'story-src', 'state.json'), st);
    return { ok: true, idempotent: false, answer: record, gate: st.gate ?? null, update: st.update };
  }
  const allowed = pq.options?.length ? pq.options : options;
  const okChoice = pq.options?.length ? allowed.some(o => (o.key ?? o) === choice) : (allowed.some(o => o.key === choice) || optionKeys.has(choice));
  if (allowed.length && !okChoice) throw new GateError(`非法选择「${choice}」`);
  const record = { id, basis, ...(pq.stage ? { stage: pq.stage } : {}), question: pq.question ?? id, options: allowed.map(o => o.key ?? o), choice, reply, received_at: nowIso() };
  st.answers.push(record);
  const optObj = options.find(o => o.key === choice);
  if (id.startsWith('materials')) {
    const matDoc = readJsonStrict(path.join(featureDir, 'AR', 'story-src', 'materials.json'), 'materials.json');
    const confirmedItems = Array.isArray(matDoc?.items)
      ? matDoc.items.filter(i => i?.kind !== 'answer').map(i => ({
        id: i.id, class: i.class, version: i.version, sha256: i.sha256,
        ...(i.reading?.sha256 ? { reading_sha256: i.reading.sha256 } : {}),
      }))
      : [];
    st.gate = optObj?.request
      ? { id, basis, decision: choice, pending_supplement: true }
      : { id, basis, decision: choice, confirmed_items: confirmedItems };
  }
  if (pq.stage === 'update' || id.startsWith('update-materials')) {
    st.update = {
      ...(st.update ?? {}),
      stage: 'inputs',
      inputs_basis: st.update?.inputs_basis ?? basis,
      confirmed_basis: optObj?.request ? null : basis,
      decision: choice,
      pending_supplement: Boolean(optObj?.request),
    };
  }
  delete st.pending_question;
  atomicWriteJson(path.join(featureDir, 'AR', 'story-src', 'state.json'), st);
  return { ok: true, idempotent: false, answer: record, gate: st.gate ?? null, ...(st.update ? { update: st.update } : {}) };
}

export function buildFeedbackEnvelope(projectRoot, feature, items, { providerId = 'story-cli' } = {}) {
  const read = readBlueprint(projectRoot, feature, 'draft', feature);
  if (read.status !== 'ok') throw new GateError(`蓝图 ${feature} 不可读（${read.status}）`);
  const rev = Number(read.blueprint.revision ?? 1);
  const envelope = { artifact: 'blueprint-review-feedback@1', blueprint_id: String(read.blueprint.blueprint_id), component_id: String(read.blueprint.component_id), source_revision: rev, provider: { provider_id: providerId, collected_at: nowIso() }, items: (items ?? []).map(it => ({ ...it, source_revision: it.source_revision ?? rev })) };
  const intake = loadNative(projectRoot).module('scripts/utils/blueprint-host-seams.ts').validateBlueprintReviewFeedback(envelope, read.blueprint);
  const blockers = (intake.issues ?? []).filter(i => i.severity === 'BLOCKER');
  if (blockers.length) throw new GateError(`反馈信封校验失败：${blockers.map(b => `${b.id}(${b.path}): ${b.message}`).join('；')}`);
  return { ok: true, envelope, intake };
}

function validateOperationOutcomes(projectRoot, blueprint) {
  const native = loadNative(projectRoot), lite = native.module('scripts/utils/lite-json-schema.ts');
  const schema = readJsonStrict(KA_SCHEMA_FILE, 'knowledge-application.schema.json');
  const addrIndex = native.module('scripts/utils/blueprint-addressing.ts').stableAddressIndex(blueprint);
  const problems = [], validArrays = [], validNodes = new Set(), contractOps = new Map(), contractById = new Map();
  for (const [i, c] of (blueprint?.contracts ?? []).entries()) {
    const info = { contractIndex: i, contractId: c?.contract_id, loc: `contracts[${i}]`, opId: c?.operation?.operation_id ?? null, opSrcRef: String(c?.operation?.source_ref ?? '').split('#')[0].trim() };
    if (c?.contract_id) contractById.set(`contract:${c.contract_id}`, info);
    if (info.opId) contractOps.set(info.opId, info);
    if (c?.operation_outcomes !== undefined) { validNodes.add(c); validArrays.push({ kind: 'contract', list: c.operation_outcomes, owner: `contract:${c.contract_id}`, loc: `contracts[${i}]` }); }
  }
  const rtView = (blueprint?.design_views ?? []).find(v => v?.view_id === 'runtime') ?? blueprint?.design_views?.runtime;
  for (const [i, f] of (rtView?.runtime_data_flows ?? []).entries()) for (const [j, m] of (f?.mutations ?? []).entries()) if (m?.operation_outcomes !== undefined) { validNodes.add(m); validArrays.push({ kind: 'mutation', list: m.operation_outcomes, mutation: m, flow: f, owner: `view:runtime/flow:${f.flow_id}#${m.mutation_id}`, loc: `runtime_data_flows[${i}].mutations[${j}]` }); }
  for (const [i, d] of (blueprint?.decisions_and_gaps?.decisions ?? []).entries()) if (d?.operation_outcomes !== undefined) {
    const tgt = String(d?.target_ref ?? '');
    if (!/^view:[^/]+\/node:[^/]+$/.test(tgt) || !addrIndex.has(tgt)) problems.push(`decisions[${i}]（${d.decision_id}）：单数 target_ref「${tgt || '缺失'}」须指向存在的 view:<v>/node:<n>`);
    validNodes.add(d); validArrays.push({ kind: 'decision', list: d.operation_outcomes, owner: `decision:${d.decision_id}`, loc: `decisions[${i}]` });
  }
  const scan = (obj, loc) => {
    if (!obj || typeof obj !== 'object') return;
    if (Array.isArray(obj)) { obj.forEach((v, i) => scan(v, `${loc}[${i}]`)); return; }
    for (const [k, v] of Object.entries(obj)) {
      if (k === 'operation_outcomes' && !validNodes.has(obj)) problems.push(`${loc}.operation_outcomes：非法挂载位置——仅限 contracts、runtime_data_flows.mutations 或 decisions`);
      if (v && typeof v === 'object') scan(v, `${loc}.${k}`);
    }
  };
  scan(blueprint, '$');
  const opOwners = new Map(), forbiddenIndex = new Map();
  for (const { kind, list, mutation, flow, owner, loc } of validArrays) {
    for (const v of lite.validateLiteSchema(list, { $ref: '#/$defs/operationOutcomes' }, schema)) problems.push(`${loc}.operation_outcomes ${v.path}：${v.message}`);
    if (!Array.isArray(list)) continue;
    for (const op of list) {
      if (!op?.operation_id) continue;
      if (kind === 'mutation') {
        const directContract = contractOps.get(op.operation_id) ?? null;
        const explicitRefContract = !directContract
          ? [...(op.source_refs ?? []), ...(mutation?.external_contract_refs ?? []), ...(mutation?.contract_ref ? [mutation.contract_ref] : [])]
            .map(r => contractById.get(String(r ?? '').trim())
              ?? (contractOps.size && String(r ?? '').trim()
                ? [...contractOps.values()].find(ci => ci.opSrcRef && String(r).split('#')[0].trim() === ci.opSrcRef && ci.opId === op.operation_id)
                : null))
            .find(Boolean) ?? null
          : null;
        const targetContract = directContract ?? explicitRefContract;
        if (targetContract) {
          problems.push(`${loc}（${op.operation_id}）：外部契约操作不能挂在 runtime mutation，请迁至 ${targetContract.loc}.operation_outcomes（contract:${targetContract.contractId}）`);
        }
      }
      if (opOwners.has(op.operation_id) && opOwners.get(op.operation_id) !== owner) problems.push(`operation_id「${op.operation_id}」被 ${opOwners.get(op.operation_id)} 与 ${owner} 重复登记`);
      opOwners.set(op.operation_id, owner);
      if (op.authority_ref && /^(decision|gap):/.test(op.authority_ref) && !addrIndex.has(op.authority_ref)) problems.push(`${loc}（${op.operation_id}）：authority_ref「${op.authority_ref}」不在蓝图决定/缺口中`);
      const seenKinds = new Set();
      for (const o of op.outcomes ?? []) {
        if (!o?.kind) continue;
        if (seenKinds.has(o.kind)) problems.push(`${loc}（${op.operation_id}）：outcome kind「${o.kind}」重复`);
        seenKinds.add(o.kind);
        if (o.applicability === 'applies') {
          const allowed = new Set(o.allowed_actions ?? []), clash = (o.forbidden_actions ?? []).filter(a => allowed.has(a));
          if (clash.length) problems.push(`${loc}（${op.operation_id}/${o.kind}）：动作「${clash.join('、')}」同时出现在 allowed 与 forbidden`);
          forbiddenIndex.set(`${op.operation_id}/${o.kind}`, new Set(o.forbidden_actions ?? []));
        }
      }
      const miss = OUTCOME_KINDS.filter(k => !seenKinds.has(k));
      if (miss.length) problems.push(`${loc}（${op.operation_id}）：缺少写操作分支 ${miss.join('、')}`);
    }
  }
  for (const [addr, node] of addrIndex) for (const sec of ['criteria', 'boundaries', 'performance']) for (const it of node?.acceptance?.[sec] ?? []) {
    const opId = it?.operation_id ?? (typeof it?.operation_ref === 'string' ? it.operation_ref.split('/')[0] : null);
    const kind = it?.outcome_kind ?? (typeof it?.operation_ref === 'string' ? it.operation_ref.split('/')[1] : null);
    const req = it?.required_action ?? it?.action_id ?? null;
    if (opId && kind && req && forbiddenIndex.get(`${opId}/${kind}`)?.has(req)) problems.push(`验收 ${addr}（${it.id ?? sec}）：要求在 ${opId}/${kind} 下执行已禁止动作「${req}」`);
  }
  return problems;
}

function answerFamily(id) {
  const s = String(id ?? '');
  if (s.startsWith('materials-')) return 'materials';
  if (s.startsWith('update-materials-')) return 'update-materials';
  return s;
}

function normalizeBlueprintCandidate(native, YAML, rawBytes) {
  let rawDraft;
  try { rawDraft = YAML.parse(rawBytes.toString('utf-8')); } catch (err) {
    return { ok: false, error: err };
  }
  if (!rawDraft || typeof rawDraft !== 'object' || Array.isArray(rawDraft)) {
    return { ok: true, draft: rawDraft, candBytes: rawBytes, candSha: sha256Hex(rawBytes) };
  }
  const draftCopy = structuredClone(rawDraft);
  if (draftCopy.discovery && typeof draftCopy.discovery === 'object' && !Array.isArray(draftCopy.discovery)) {
    const hadRev = Object.prototype.hasOwnProperty.call(draftCopy, 'revision');
    const validRev = hadRev && Number.isFinite(Number(draftCopy.revision));
    if (!validRev) draftCopy.revision = 1;
    native.module('scripts/utils/design-repair-unattended.ts').refreshBlueprintFingerprints(draftCopy);
    if (!hadRev) delete draftCopy.revision;
    else if (!Number.isFinite(Number(rawDraft.revision))) draftCopy.revision = rawDraft.revision;
  }
  const candBytes = Buffer.from(YAML.stringify(draftCopy), 'utf-8');
  return { ok: true, draft: draftCopy, candBytes, candSha: sha256Hex(candBytes) };
}

/** 判定当前盘面工作稿相对既定质询轮次是否仍未改动（纯 SHA 命中零 ts-node，仅不一致时归一化复核）。 */
export function isBlueprintWorkingDraftCurrentForRound(projectRoot, workRel, roundRec, candidatePath = null) {
  if (!roundRec) return { current: false, missing: true, workSha: null };
  if (candidatePath) {
    const candAbs = path.resolve(projectRoot, candidatePath);
    if (!fs.existsSync(candAbs)) return { current: false, missing: true, workSha: null };
    const candBytes = fs.readFileSync(candAbs), rawSha = sha256Hex(candBytes);
    if (rawSha === roundRec.candidate_sha256) return { current: true, missing: false, workSha: rawSha };
    if (fs.existsSync(path.join(path.resolve(projectRoot || '.'), 'framework', 'harness', 'package.json'))) {
      const native = loadNative(projectRoot);
      const norm = normalizeBlueprintCandidate(native, native.require('yaml'), candBytes);
      if (norm.ok && norm.candSha === roundRec.candidate_sha256) return { current: true, missing: false, workSha: rawSha };
    }
    return { current: false, missing: false, workSha: rawSha };
  }
  const targetRel = roundRec.work_draft_path || workRel;
  if (!targetRel) return { current: true, missing: false, workSha: null };
  const targetAbs = path.resolve(projectRoot, ...posix(targetRel).split('/'));
  if (!fs.existsSync(targetAbs)) return { current: false, missing: true, workSha: null };
  const curBytes = fs.readFileSync(targetAbs), curSha = sha256Hex(curBytes);
  if (roundRec.work_draft_sha256 && curSha === roundRec.work_draft_sha256) {
    return { current: true, missing: false, workSha: curSha };
  }
  if (curSha === roundRec.candidate_sha256) return { current: true, missing: false, workSha: curSha };
  if (fs.existsSync(path.join(path.resolve(projectRoot || '.'), 'framework', 'harness', 'package.json'))) {
    const native = loadNative(projectRoot);
    const norm = normalizeBlueprintCandidate(native, native.require('yaml'), curBytes);
    if (norm.ok && norm.candSha === roundRec.candidate_sha256) return { current: true, missing: false, workSha: curSha };
  }
  return { current: false, missing: false, workSha: curSha };
}

function emptyFlowProjectionProblems(reviewMd, draft) {
  const lines = String(reviewMd ?? '').split(/\r?\n/);
  const anchorIdx = lines.findIndex(l => l.includes('<a id="flows"></a>'));
  const headingAfterAnchor = anchorIdx >= 0 ? lines.findIndex((l, idx) => idx >= anchorIdx && /^##\s+/.test(l.trim())) : -1;
  const start = headingAfterAnchor >= 0 ? headingAfterAnchor : lines.findIndex(l => /^##\s+(?:\d+\s+)?关键流程(?:\s|$)/.test(l.trim()));
  if (start < 0) return [];
  const end = lines.findIndex((l, idx) => idx > start && /^##\s+/.test(l.trim()));
  const section = lines.slice(start + 1, end > start ? end : lines.length);
  const headings = [];
  for (let i = 0; i < section.length; i += 1) {
    const m = /^###\s+(.+)$/.exec(section[i].trim());
    if (m) headings.push({ idx: i, title: m[1].trim() });
  }
  if (!headings.length) return [];
  const rtView = (draft?.design_views ?? []).find(v => v?.view_id === 'runtime') ?? draft?.design_views?.runtime;
  const flows = Array.isArray(rtView?.runtime_data_flows) ? rtView.runtime_data_flows : [];
  const problems = [];
  for (let k = 0; k < headings.length; k += 1) {
    const from = headings[k].idx + 1;
    const to = k + 1 < headings.length ? headings[k + 1].idx : section.length;
    const body = section.slice(from, to).filter(l => {
      const t = l.trim();
      return t.length > 0 && !t.startsWith('<a ');
    });
    if (!body.length) {
      const matches = flows.filter(f => String(f?.name ?? f?.flow_id ?? '').trim() === headings[k].title || String(f?.flow_id ?? '').trim() === headings[k].title);
      const flow = matches.length === 1 ? matches[0] : null;
      const revTag = draft?.revision != null ? `r${draft.revision}` : '当前候选';
      const fid = flow?.flow_id ? `view:runtime/flow:${flow.flow_id}` : `投影位置 ## 6 关键流程 · ### ${headings[k].title}（未唯一匹配 flow_id）`;
      problems.push(`[review_projection] ${revTag} 评审投影「## 6 关键流程 · ### ${headings[k].title}」内容为空（${fid}）：请在设计中补充有效流程描述、steps/ordered_steps、consumers、flow 图或有效读者导引，使独立读者能从投影直接读清流程`);
    }
  }
  return problems;
}

const questioningDispatchPrompt = (rec) =>
  `请按 \`${rec.task}\` 独立质询（只读蓝图候选、采用原件、有效人答与审查投影，只写唯一报告 \`${rec.report}\`）；结束时仅按任务书回件要求返回 4 字段短回执 JSON（\`report_path\` 固定填 \`${path.posix.basename(rec.report)}\`）。`;

export const questioningReceiveCommand = (cliCommand, featureId, rec, provider) =>
  `${cliCommand} review --feature ${featureId} --target blueprint --receive --task ${rec.task} --provider ${provider || rec.provider_label || '<本轮独立提供者>'} --completion '<HOST_COMPLETION_JSON>' --receipt '<RAW_RECEIPT_JSON>'`;

const questioningAdmitCommand = (cliCommand, featureId) =>
  `${cliCommand} review --feature ${featureId} --admit`;

function collectReaderSources(projectRoot, featureDir, draft, blueprintId, upstreamIssues = [], { sourceIndex = null } = {}) {
  const canonicalFull = path.join(featureDir, 'blueprint', 'component-blueprint.yaml');
  const srcDir = path.join(featureDir, 'AR', 'story-src');
  const featRel = posix(path.relative(projectRoot, featureDir)), srcLines = [], seen = new Set(), blockingGaps = [];
  const digestCache = new Map();
  const getDigest = (clean) => {
    if (!digestCache.has(clean)) {
      const abs = path.isAbsolute(clean) ? clean : path.resolve(projectRoot, clean);
      digestCache.set(clean, fileDigest(abs));
    }
    return digestCache.get(clean);
  };
  const addLine = (key, line) => {
    if (!key || seen.has(key)) return;
    seen.add(key);
    srcLines.push(line);
  };
  const addGap = (msg) => {
    if (!msg || blockingGaps.includes(msg)) return;
    blockingGaps.push(msg);
  };
  const addRef = (group, label, relOrProj, { where = '', required = false } = {}) => {
    const rawRef = posix(String(relOrProj ?? '').trim()).replace(/^\.\//, '');
    const clean = rawRef.split('#')[0].trim();
    const key = clean ? `${group}::${rawRef}::${where}` : '';
    if (!key || seen.has(key)) return;
    const sha = getDigest(clean);
    if (!sha) {
      if (required) addGap(`${label} 引用的文件 ${rawRef} 缺失或不可读（请检查 ${featRel}/AR/story-src/materials.json 或恢复原件路径 ${clean}）`);
      addLine(key, `- ${label}：\`${rawRef}\`（缺失）`);
      return;
    }
    const loc = where ? `（出处：${where}，sha256:${sha}）` : `（sha256:${sha}）`;
    addLine(key, `- ${label}：\`${rawRef}\`${loc}`);
  };
  const manifest = readManifest({ srcDir, featureRoot: featureDir });
  let matIssue = null;
  if (manifest === 'broken') {
    matIssue = `${featRel}/AR/story-src/materials.json 损坏或不可解析（请修复或重跑 \`story-cli import --feature ${blueprintId}\`）`;
  } else if (manifest?.invalidSchema) {
    matIssue = `${featRel}/AR/story-src/materials.json 仅支持 schema 1（当前 ${manifest.schema ?? '缺失'}）`;
  }
  const srcIndex = sourceIndex ?? sourcesForBlueprintCandidate(projectRoot, blueprintId, draft, { canonicalPath: canonicalFull, issues: upstreamIssues });
  const reqRow = (srcIndex.requirements ?? []).find(r => r?.requirement === blueprintId) ?? null;
  const reqFiles = reqRow?.files ?? [];
  const reqImagePaths = new Set(reqFiles.filter(f => f?.role === 'image' && f?.path).map(f => posix(String(f.path)).replace(/^\.\//, '')));
  const isImgPath = p => /\.(png|jpe?g|webp|gif|svg)$/i.test(String(p ?? ''));
  for (const it of srcIndex.sources ?? []) {
    const rawSrc = posix(String(it?.path ?? '').trim()).replace(/^\.\//, '');
    const cleanSrc = rawSrc.split('#')[0].trim();
    if (!cleanSrc) continue;
    if (reqImagePaths.has(cleanSrc) && !rawSrc.includes('#')) continue;
    if (isImgPath(cleanSrc)) {
      addRef('adopted', `设计采用图（蓝图显式引用 ${it.item_id ?? 'source'}）`, rawSrc, { where: it.where ?? it.item_id ?? '', required: true });
    } else {
      addRef('adopted', `需求条目 ${it.item_id}（${it.kind ?? 'item'}）`, rawSrc, { where: it.where ?? it.item_id ?? '', required: true });
    }
  }
  for (const f of reqFiles) {
    if (f?.role !== 'image' || !f?.path) continue;
    addRef('adopted', `设计采用图（${f.source_id ?? 'image'}@v${f.version ?? 1}）`, f.path, { required: true });
  }
  for (const f of reqFiles) {
    if (f?.role === 'image' || !f?.path) continue;
    const roleLabel = f.kind === 'draft'
      ? `已采用聚合阅读稿（${f.source_id}@v${f.version}）`
      : f.role === 'original'
        ? `${f.source_id}@v${f.version} 原件`
        : `${f.source_id}@v${f.version} 阅读稿`;
    addRef('adopted', roleLabel, f.path, { required: true });
  }
  for (const sup of srcIndex.support ?? []) {
    const rawSup = posix(String(sup?.path ?? '').trim()).replace(/^\.\//, '');
    const clean = rawSup.split('#')[0].trim();
    if (!clean) continue;
    const isAdoptedImgOrAnchored = reqImagePaths.has(clean) || rawSup.includes('#');
    if (isAdoptedImgOrAnchored && getDigest(clean)) {
      addRef(isImgPath(clean) ? 'adopted' : 'support', `${isImgPath(clean) ? '设计采用图引用' : '支撑来源'}（${sup.where ?? 'support'}）`, rawSup, { where: sup.where ?? '' });
    }
  }
  for (const af of srcIndex.authorityFiles ?? []) {
    const refs = (af.refs ?? []).map(r => r.ref).slice(0, 3).join('、');
    addRef('support', `契约权威（${refs || 'contracts'}）`, af.path, { required: true });
  }
  for (const pf of srcIndex.projectFiles ?? []) {
    addRef('support', `${pf.role === 'design_file' ? '设计记录' : '工程文件'}（${pf.where}）`, pf.path, { where: pf.where ?? '' });
  }
  for (const cf of reqRow?.conflictFiles ?? []) {
    if (cf?.path) addRef('conflict', `冲突核源（${cf.source_id ?? 'conflict'}@v${cf.version ?? 1}）`, cf.path, { required: true });
  }
  for (const cf of srcIndex.conflicts ?? []) {
    const rawCf = posix(String(cf?.path ?? '').trim()).replace(/^\.\//, '');
    const clean = rawCf.split('#')[0].trim();
    if (!clean) continue;
    if (getDigest(clean)) addRef('conflict', `冲突核源（${cf.where ?? 'conflict'}）`, rawCf, { where: cf.where ?? '' });
  }
  const idxProblems = srcIndex.problems ?? [];
  for (const prob of idxProblems) {
    addGap(prob);
    addLine(`prob:${prob}`, `- 【来源缺口】${prob}`);
  }
  if (matIssue) {
    addGap(matIssue);
    if (!idxProblems.some(p => /materials\.json|材料索引/.test(p))) addLine(`prob:mat:${blueprintId}`, `- 【来源缺口】${matIssue}`);
  } else if (manifest && !reqRow && (srcIndex.sources ?? []).length > 0) {
    const reqGap = `来源索引缺少本单（${blueprintId}）的 requirements 行（禁止回退取其他需求行，也不视作无材料）`;
    addGap(reqGap);
    if (!idxProblems.some(p => p.includes(blueprintId) && /requirements|材料索引/.test(p))) addLine(`prob:req:${blueprintId}`, `- 【来源缺口】${reqGap}`);
  }
  const docRefreshAbs = path.join(featureDir, 'AR', 'story-src', 'doc-refresh.md');
  if (fs.existsSync(docRefreshAbs)) addRef('support', '当前会议判断与材料排除决定（doc-refresh.md）', `${featRel}/AR/story-src/doc-refresh.md`);
  const stPath = path.join(featureDir, 'AR', 'story-src', 'state.json'), st = readJsonOrNull(stPath), ansLines = [];
  const answers = st?.answers ?? [];
  const lastByFamily = new Map();
  for (const [i, a] of answers.entries()) lastByFamily.set(answerFamily(a?.id), i);
  for (const [i, a] of answers.entries()) {
    const fam = answerFamily(a?.id);
    const isLatestOfFamily = lastByFamily.get(fam) === i;
    const isCur = fam === 'materials'
      ? (st?.gate?.basis ? a.basis === st.gate.basis && isLatestOfFamily : isLatestOfFamily)
      : isLatestOfFamily;
    ansLines.push(`- ${isCur ? '【当前有效】' : '【历史已替换】'} \`${a.id}\`（basis=${a.basis}，choice=${a.choice}，received=${a.received_at}）：${a.reply}`);
  }
  return {
    srcLines: srcLines.length ? srcLines : ['- （未见已导入材料或作用域来源）'],
    ansLines: ansLines.length ? ansLines : ['- （本轮尚无有效人答记录）'],
    blockingGaps,
  };
}

const PRE_QUESTIONING_SKIP_IDS = new Set(['blueprint_source_fingerprint_mismatch']);
const GRAPH_BLOCK_IDS = new Set(['blueprint_graph_address_index_invalid', 'blueprint_generated_graph_shape_invalid', 'blueprint_generated_graph_parse_failed', 'blueprint_generated_graph_ref_missing']);
const READER_GUIDE_NON_BLOCKING_WARN_IDS = new Set(['blueprint_reader_guide_missing', 'blueprint_reader_guide_heading_demoted', 'blueprint_reader_guide_fence_closed']);
const isPostQuestioningIssue = issue => {
  const id = String(issue?.id ?? ''), p = String(issue?.path ?? '');
  return id.startsWith('blueprint_questioning_') || id.startsWith('blueprint_admission_') || PRE_QUESTIONING_SKIP_IDS.has(id)
    || p === '$.review_summary.questioning' || p.startsWith('$.review_summary.questioning.');
};

export function inspectQuestioningRound(projectRoot, rec, { requireReceived = false } = {}) {
  const problems = [];
  if (!rec) return { ok: false, problems: ['质询轮次记录缺失'], candidateAbs: null, taskAbs: null, reportAbs: null, mergedAbs: null, mergedDoc: null };
  const candAbs = rec.candidate ? path.resolve(projectRoot, ...String(rec.candidate).split('/')) : null;
  if (!candAbs || !fs.existsSync(candAbs)) problems.push(`候选 ${rec.candidate ?? '缺失'} 不存在`);
  else if (fileDigest(candAbs) !== rec.candidate_sha256) problems.push(`候选 ${rec.candidate} 盘面摘要与记录不一致`);
  const taskAbs = rec.task ? path.resolve(projectRoot, ...String(rec.task).split('/')) : null;
  if (!taskAbs || !fs.existsSync(taskAbs)) problems.push(`任务 ${rec.task ?? '缺失'} 不存在`);
  else if (fileDigest(taskAbs) !== rec.task_sha256) problems.push(`任务 ${rec.task} 盘面摘要与记录不一致`);
  const reviewProjAbs = rec.review_projection ? path.resolve(projectRoot, ...String(rec.review_projection).split('/')) : null;
  if (rec.review_projection) {
    if (!reviewProjAbs || !fs.existsSync(reviewProjAbs)) problems.push(`评审投影 ${rec.review_projection} 不存在`);
    else if (rec.review_projection_sha256 && fileDigest(reviewProjAbs) !== rec.review_projection_sha256) {
      problems.push(`评审投影 ${rec.review_projection} 盘面摘要与签发记录不一致`);
    }
  }
  let reportAbs = null, mergedAbs = null, mergedDoc = null;
  if (requireReceived || rec.received) {
    if (!rec.received) {
      problems.push(`轮次（round ${rec.round_id ?? '?'}）尚未完成 review --receive`);
    } else {
      reportAbs = rec.report ? path.resolve(projectRoot, ...String(rec.report).split('/')) : null;
      if (!reportAbs || !fs.existsSync(reportAbs)) problems.push(`质询报告 ${rec.report ?? '缺失'} 不存在`);
      else if (fileDigest(reportAbs) !== rec.received.report_sha256) problems.push(`质询报告 ${rec.report} 盘面字节与收件记录不一致`);
      mergedAbs = rec.received.merged_path ? path.resolve(projectRoot, ...String(rec.received.merged_path).split('/')) : null;
      if (!mergedAbs || !fs.existsSync(mergedAbs)) problems.push(`已合并质询 ${rec.received.merged_path ?? '缺失'} 不存在`);
      else if (fileDigest(mergedAbs) !== rec.received.merged_sha256) problems.push(`已合并质询 ${rec.received.merged_path} 盘面字节与收件记录不一致`);
      else {
        try {
          mergedDoc = readJsonStrict(mergedAbs, rec.received.merged_path);
          if (!mergedDoc || typeof mergedDoc !== 'object' || !Array.isArray(mergedDoc.items)) {
            problems.push(`已合并质询 ${rec.received.merged_path} 缺少合法 items 数组`);
          }
        } catch (err) {
          problems.push(`已合并质询 ${rec.received.merged_path} 不可读（${err.message}）`);
        }
      }
    }
  }
  return { ok: problems.length === 0, problems, candidateAbs: candAbs, taskAbs, reportAbs, mergedAbs, mergedDoc };
}

/**
 * 无写入校验蓝图质询报告是否满足原生报告合同（供 resolveBlueprintQuestioningState、prepareQuestioning、receiveQuestioning 共用）：
 * 核对候选、任务签名范围、前次累计真源、原生解析、累计合并与 validateBlueprintQuestioning。
 */
export function inspectQuestioningReportReceivability(projectRoot, roundRec, { providerId = null, preloadedCandidateBytes = null, preloadedReplyBytes = null } = {}) {
  const problems = [];
  if (!roundRec?.report || !roundRec?.candidate || !roundRec?.task) {
    return { ok: false, problems: ['质询轮次缺少 report / candidate / task 路径'], reportPresent: false };
  }
  const replyFull = path.resolve(projectRoot, ...posix(roundRec.report).split('/'));
  if (!preloadedReplyBytes && !fs.existsSync(replyFull)) {
    return { ok: false, problems: [`找不到质询报告：${roundRec.report}`], reportPresent: false };
  }
  const candFull = path.resolve(projectRoot, ...posix(roundRec.candidate).split('/'));
  const taskFull = path.resolve(projectRoot, ...posix(roundRec.task).split('/'));
  if (!preloadedCandidateBytes && !fs.existsSync(candFull)) {
    return { ok: false, problems: [`找不到质询候选：${roundRec.candidate}`], reportPresent: true };
  }
  if (!fs.existsSync(taskFull)) {
    return { ok: false, problems: [`找不到质询任务：${roundRec.task}`], reportPresent: true };
  }
  const replyBytes = preloadedReplyBytes ?? fs.readFileSync(replyFull);
  const replySha = sha256Hex(replyBytes);
  const candBytes = preloadedCandidateBytes ?? fs.readFileSync(candFull);
  let prevQ;
  if (roundRec.previous_merged_path) {
    const prevAbs = path.resolve(projectRoot, ...posix(roundRec.previous_merged_path).split('/'));
    if (!fs.existsSync(prevAbs) || fileDigest(prevAbs) !== roundRec.previous_merged_sha256) {
      return {
        ok: false,
        problems: [`已绑定的累计质询真源 ${roundRec.previous_merged_path} 缺失或摘要不一致`],
        reportPresent: true,
        replySha,
        replyBytes,
      };
    }
    try {
      prevQ = readJsonStrict(prevAbs, roundRec.previous_merged_path);
    } catch (e) {
      return { ok: false, problems: [String(e?.message ?? e)], reportPresent: true, replySha, replyBytes };
    }
  }
  try {
    const native = loadNative(projectRoot);
    const draft = native.require('yaml').parse(candBytes.toString('utf-8'));
    const bq = native.module('scripts/utils/blueprint-questioning.ts');
    const parsed = bq.parseIndependentQuestioningOutput(replyBytes.toString('utf-8'));
    const signed = bq.readSignedQuestioningScopes(fs.readFileSync(taskFull, 'utf-8').split(/\r?\n/));
    const reportBlockers = (parsed?.items ?? []).filter(i => i?.disposition === 'blocker').length;
    const effectiveProvider = String(providerId || roundRec.provider_label || 'independent-reviewer').trim();
    const cache = new Map();
    const merged = bq.mergeIndependentQuestioningResult(
      draft, parsed, effectiveProvider, prevQ, roundRec.selected_scopes,
      { path: roundRec.report, sha256: replySha }, signed,
      {
        projectRoot,
        readSignedFile: f => (cache.has(f) ? cache.get(f) : cache.set(f, fs.existsSync(path.resolve(projectRoot, f)) ? fs.readFileSync(path.resolve(projectRoot, f), 'utf-8') : null).get(f)),
      },
    );
    const blockers = (merged.items ?? []).filter(i => i?.disposition === 'blocker');
    const mergedDraft = { ...draft, review_summary: { ...(draft.review_summary ?? {}), questioning: merged } };
    const blockerItemPaths = new Set(
      (merged.items ?? []).map((it, idx) => (it?.disposition === 'blocker' ? `$.review_summary.questioning.items[${idx}]` : null)).filter(Boolean),
    );
    const qStructIssues = bq.validateBlueprintQuestioning(mergedDraft, projectRoot).filter((i) => {
      if (i.id === 'blueprint_admission_false_pass') return false;
      if (i.id === 'blueprint_questioning_unchanged_not_verified' && blockerItemPaths.has(String(i.path ?? '').replace(/\.disposition$/, ''))) return false;
      return true;
    });
    for (const i of qStructIssues) problems.push(`${i.id}(${i.path}): ${i.message}`);
    return {
      ok: problems.length === 0,
      problems,
      reportPresent: true,
      draft,
      parsed,
      signed,
      merged,
      blockers,
      reportBlockers,
      replySha,
      replyBytes,
    };
  } catch (e) {
    return {
      ok: false,
      problems: [String(e?.message ?? e)],
      reportPresent: true,
      replySha,
      replyBytes,
    };
  }
}

function precheckQuestioningDraft(native, projectRoot, draft, canonicalFull) {
  const candRel = relDisplay(projectRoot, canonicalFull);
  if (!draft || typeof draft !== 'object' || Array.isArray(draft)) {
    throw new GateError(
      `质询派单前诊断未通过（${candRel} 根结构非法，已阻断写盘）：\n- [$] 蓝图候选必须为 YAML 映射对象\n- 因前置缺失未执行：validateComponentBlueprintUpstream、validateOperationOutcomes、blueprintKnowledge、designStatPoints、inspectBlueprintReaderGuide`,
    );
  }
  const problems = [], warnings = [], skipped = [], seenKeys = new Set();
  const addProblem = (key, msg) => {
    if (seenKeys.has(key)) return;
    seenKeys.add(key);
    problems.push(msg);
  };
  const rawUpstreamIssues = native.module('scripts/utils/component-blueprint-validator.ts')
    .validateComponentBlueprintUpstream(draft, { projectRoot, canonicalPath: canonicalFull });
  const upstreamIssues = rawUpstreamIssues
    .filter(i => (i?.severity === 'BLOCKER' || GRAPH_BLOCK_IDS.has(i?.id)) && !isPostQuestioningIssue(i));
  for (const i of upstreamIssues) {
    addProblem(`${i.id}|${i.path ?? '$'}`, `[${i.id}] ${i.path ?? '$'}：${i.message}（由设计作者在 ${candRel} 修正）`);
  }
  const addrBroken = upstreamIssues.some(i => i.id === 'blueprint_address_duplicate');
  let bpKnowledge = null;
  if (addrBroken) {
    skipped.push('validateOperationOutcomes、blueprintKnowledge、designStatPoints（因 blueprint_address_duplicate 地址索引未成立而未执行）');
  } else {
    try {
      for (const [idx, p] of validateOperationOutcomes(projectRoot, draft).entries()) {
        addProblem(`operation_outcomes|${idx}|${p}`, `[operation_outcomes] ${p}（由设计作者在 ${candRel} 修正）`);
      }
    } catch (e) {
      addProblem('operation_outcomes|err', `[operation_outcomes] 校验失败：${e?.message ?? e}`);
      skipped.push('operation_outcomes 后续细项（因前置异常未完成）');
    }
    try {
      bpKnowledge = blueprintKnowledge(projectRoot, draft);
      for (const [idx, p] of (bpKnowledge.problems ?? []).entries()) {
        addProblem(`knowledge_application|${idx}|${p}`, `[knowledge_application] ${p}（由设计作者在 ${candRel} 修正）`);
      }
      const stat = designStatPoints({ blueprint: draft, addresses: bpKnowledge.addresses });
      for (const [idx, p] of (stat.problems ?? []).entries()) {
        addProblem(`stat_points|${idx}|${p}`, `[stat_points] ${p}（由设计作者在 ${candRel} 修正）`);
      }
      for (const d of stat.details ?? []) {
        for (const [idx, p] of (d.problems ?? []).entries()) {
          addProblem(`stat_points:${d.id}|${idx}|${p}`, `[stat_points:${d.id}] ${p}（由设计作者在 ${candRel} 修正）`);
        }
      }
    } catch (e) {
      addProblem('knowledge_application|err', `[knowledge_application] 知识应用诊断失败：${e?.message ?? e}`);
      skipped.push('designStatPoints（因知识应用诊断异常未执行）');
    }
  }
  try {
    if (draft?.review_summary?.reader_guide !== undefined) {
      const guide = native.module('scripts/utils/blueprint-reader-guide.ts').inspectBlueprintReaderGuide(draft);
      for (const d of guide.diagnostics ?? []) {
        const key = `${d.id}|${d.path ?? '$.review_summary.reader_guide'}`;
        if (READER_GUIDE_NON_BLOCKING_WARN_IDS.has(d?.id)) {
          if (!seenKeys.has(key)) {
            seenKeys.add(key);
            warnings.push(`[${d.id}] ${d.path ?? '$.review_summary.reader_guide'}：${d.message}`);
          }
          continue;
        }
        addProblem(key, `[${d.id}] ${d.path ?? '$.review_summary.reader_guide'}：${d.message}（当前期望 source_digest=${guide.sourceDigest}；请由设计作者刷新或移除陈旧 reader_guide）`);
      }
    }
  } catch (e) {
    addProblem('reader_guide|err', `[reader_guide] 阅读导引诊断失败：${e?.message ?? e}`);
  }
  if (problems.length) {
    throw new GateError(
      `质询派单前诊断发现 ${problems.length} 项阻断（未生成 task.md / 未改写 state.json）：\n- ${problems.join('\n- ')}`
      + (skipped.length ? `\n- 因前置缺失未执行检查项：${skipped.join('；')}` : ''),
    );
  }
  return { bpKnowledge, warnings, rawUpstreamIssues };
}

export function prepareQuestioning(projectRoot, blueprintId, { candidatePath = null, beforeBlueprintPath = null, changedDependencies = [], forceFull = false, forceNew = false, taskPath = null, completion = null, reason = '', providerLabel = 'independent-reviewer', featureDir: explicitDir = null } = {}) {
  const native = loadNative(projectRoot), YAML = native.require('yaml'), featureDir = explicitDir ? path.resolve(explicitDir) : resolveFeatureRoot(projectRoot, blueprintId);
  const cli = resolveProjectPaths(projectRoot, blueprintId).cliCommand;
  const canonicalFull = path.join(featureDir, 'blueprint', 'component-blueprint.yaml'), candFull = candidatePath ? path.resolve(projectRoot, candidatePath) : canonicalFull;
  const bq = native.module('scripts/utils/blueprint-questioning.ts');
  const st = loadStateSafe(projectRoot, blueprintId, featureDir);
  const qReviews = (st.reviews ?? []).filter(r => r.kind === 'blueprint_questioning');
  const active = qReviews.at(-1);

  // 先核当前待收轮次（统一消费 review.mjs:resolveBlueprintQuestioningState），优先于候选变化、预检、--new、--full 与 --before
  const paths = resolveProjectPaths(projectRoot, blueprintId);
  let pendingWithdrawal = null;
  if (active && !active.superseded && !active.received) {
    const qState = resolveBlueprintQuestioningState(paths, st);
    const hasWithdrawalArgs = Boolean(taskPath || completion || String(reason ?? '').trim());
    if (hasWithdrawalArgs && !forceNew) {
      throw new GateError('显式替代待收轮次失败：传入 --task / --completion / --reason 时必须同时提供 --new（禁止在未传 --new 时忽略撤回参数）');
    }
    if (forceNew && hasWithdrawalArgs) {
      const taskRelArg = taskPath ? posix(path.isAbsolute(taskPath) ? path.relative(projectRoot, taskPath) : taskPath) : '';
      if (!taskRelArg || taskRelArg !== active.task) {
        throw new GateError(`显式替代待收轮次失败：必须传入当前待收任务路径 ${active.task}（实际收到：${taskRelArg || '缺失'}）`);
      }
      let compObj = null;
      try { compObj = typeof completion === 'string' ? JSON.parse(completion) : completion; } catch { compObj = null; }
      const allowedStates = new Set(['completed', 'cancelled', 'failed', 'aborted']);
      const inv = String(compObj?.invocation ?? '').trim();
      if (!compObj || !inv || !allowedStates.has(String(compObj?.state ?? '')) || (active.provider_label && inv === active.provider_label)) {
        throw new GateError('显式替代待收轮次失败：缺少真实有效的宿主调用终止信号 --completion（需含非静态 provider 的 invocation 与 completed/cancelled/failed/aborted 状态），禁止无依据覆盖待收轮次');
      }
      if (qReviews.some(r => r.received?.invocation === inv || r.withdrawn?.completion?.invocation === inv)) {
        throw new GateError(`显式替代失败：调用信号 ${inv} 已被既有轮次占用，禁止跨轮复用`);
      }
      const trimmedReason = String(reason ?? '').trim();
      if (!trimmedReason) {
        throw new GateError('显式替代待收轮次失败：必须传入 --reason <撤回/失效原因>');
      }
      if (qState.report_receivable) {
        throw new GateError(`待收任务 ${active.task} 的报告 ${active.report} 已存在且包含可收结论，禁止借撤回跳过收件；请先执行 ${qState.receive_command}`);
      }
      pendingWithdrawal = { reason: trimmedReason, completion: compObj, withdrawn_at: nowIso() };
    } else {
      const prov = active.provider_label ?? null;
      return {
        ok: true,
        reused: true,
        reused_pending: true,
        pending_action: qState.next_action,
        integrity_ok: qState.integrity_ok,
        round_id: active.round_id,
        task: active.task,
        reply: active.report,
        report_path: path.posix.basename(active.report),
        report_present: qState.report_present,
        report_receivable: qState.report_receivable,
        candidate: active.candidate,
        review: active.review_projection,
        ...(active.review_projection_sha256 ? { review_projection_sha256: active.review_projection_sha256 } : {}),
        candidate_sha256: active.candidate_sha256,
        task_sha256: active.task_sha256,
        provider: prov,
        selected_scopes: active.selected_scopes,
        contentKey: active.contentKey,
        message: qState.reason,
        ...(qState.next_action === 'wait_or_dispatch' ? { dispatch_prompt: questioningDispatchPrompt(active) } : {}),
        ...(qState.next_action === 'receive' ? { receive_command: qState.receive_command } : { replace_command: qState.replace_command }),
        ...(qState.invocation_check_guidance ? { invocation_check_guidance: qState.invocation_check_guidance } : {}),
        ...(qState.integrity_problems?.length ? { warnings: [`待收轮次提醒：${qState.integrity_problems.join('；')}`] } : {}),
        ...(active.previous_round_id !== undefined ? { previous_round_id: active.previous_round_id } : {}),
        ...(active.previous_merged_path ? { previous_merged_path: active.previous_merged_path, previous_merged_sha256: active.previous_merged_sha256 } : {}),
        ...(active.previous_reply_path ? { previous_reply_path: active.previous_reply_path, previous_reply_sha256: active.previous_reply_sha256 } : {}),
      };
    }
  }

  // 仅在准备新轮或复用已收件轮次前，核本单材料准入与系统来源物化（免 Story 原生工作若无 materials.json 不误拦）
  const matPaths = explicitDir
    ? {
      ...paths,
      featureRoot: featureDir,
      srcDir: path.join(featureDir, 'AR', 'story-src'),
      materialsPath: path.join(featureDir, 'AR', 'story-src', 'materials.json'),
      materializationPath: path.join(featureDir, 'blueprint', 'requirement-source-materialization.json'),
      statePath: path.join(featureDir, 'AR', 'story-src', 'state.json'),
    }
    : paths;
  const matReadiness = evaluateMaterialReadiness(matPaths, st);
  if (matReadiness.hasMat && matReadiness.questioningBlocker) {
    throw new GateError(`蓝图质询准备前材料准入未满足（已阻断，零写入）：${matReadiness.questioningBlocker.reason}`);
  }

  if (!fs.existsSync(candFull)) throw new GateError(`找不到蓝图候选：${posix(path.relative(projectRoot, candFull))}`);
  const workDraftBytes = fs.readFileSync(candFull), workDraftSha = sha256Hex(workDraftBytes);
  const workDraftRel = posix(path.relative(projectRoot, candFull));
  const norm = normalizeBlueprintCandidate(native, YAML, workDraftBytes);
  if (!norm.ok) {
    throw new GateError(`蓝图候选 YAML 解析失败（${relDisplay(projectRoot, candFull)}）：${norm.error?.message ?? norm.error}；因前置缺失未执行结构、四态、知识、统计点、衍生图与 reader_guide 检查`);
  }
  const { draft, candBytes, candSha } = norm;
  const { bpKnowledge, warnings: precheckWarnings, rawUpstreamIssues } = precheckQuestioningDraft(native, projectRoot, draft, canonicalFull);
  const qDirRel = `${posix(path.posix.dirname(posix(path.relative(projectRoot, canonicalFull))))}/questioning/${candSha.slice(0, 16)}`;
  const sameCandCount = qReviews.filter(r => r.candidate_sha256 === candSha).length;
  let roundDirRel = qDirRel;
  if (sameCandCount > 0) {
    let idx = sameCandCount + 1;
    while (fs.existsSync(path.join(projectRoot, ...`${qDirRel}/r${idx}`.split('/')))) idx += 1;
    roundDirRel = `${qDirRel}/r${idx}`;
  }
  const roundDirAbs = path.join(projectRoot, ...roundDirRel.split('/'));
  const guideDigest = native.module('scripts/utils/blueprint-reader-guide.ts').computeBlueprintReaderGuideSourceDigest(draft);
  const reviewInputs = native.module('scripts/utils/blueprint-review-inputs.ts').collectBlueprintReviewInputs(projectRoot, { canonicalPath: canonicalFull, bytes: candBytes, artifactSha256: `sha256:${candSha}`, blueprint: draft });
  const nestedReviewInputs = { ...reviewInputs, sourceRootRelative: posix(path.relative(roundDirAbs, projectRoot)) || '.' };
  const reviewMd = native.module('scripts/utils/blueprint-review-projection.ts').renderBlueprintReviewMarkdown(draft, `sha256:${candSha}`, nestedReviewInputs, { projectRoot, canonicalPath: canonicalFull });
  const reviewProjSha = sha256Hex(Buffer.from(reviewMd, 'utf-8'));
  const projProbs = emptyFlowProjectionProblems(reviewMd, draft);
  if (projProbs.length) {
    throw new GateError(`质询派单前人读投影检查发现 ${projProbs.length} 项阻断（未生成 task.md / 未改写 state.json）：\n- ${projProbs.join('\n- ')}`);
  }

  const sharedCandRel = `${qDirRel}/candidate.yaml`;
  const sharedCandAbs = path.join(projectRoot, ...sharedCandRel.split('/'));
  const canReuseSharedCand = !fs.existsSync(sharedCandAbs) || fileDigest(sharedCandAbs) === candSha;
  const candidateRel = canReuseSharedCand ? sharedCandRel : `${roundDirRel}/candidate.yaml`;
  const reviewRel = `${roundDirRel}/review.md`;
  const { srcLines, ansLines, blockingGaps } = collectReaderSources(projectRoot, featureDir, draft, blueprintId, rawUpstreamIssues);
  if (blockingGaps.length) {
    throw new GateError(`质询派单前必需来源检查发现 ${blockingGaps.length} 项缺口（未生成 task.md / 未改写 state.json）：\n- ${blockingGaps.join('\n- ')}`);
  }
  const revRuleRel = relDisplay(projectRoot, path.join(baseRoot(projectRoot), 'hooks', 'blueprint', 'reviewer.md'));
  const appliedCount = (bpKnowledge?.rows ?? []).filter(r => r.kind === 'constraints' && r.outcome === 'applied').length;
  const selectedCount = (bpKnowledge?.rows ?? []).filter(r => r.kind === 'patterns' && r.outcome === 'selected').length;
  const knowledgeSummary = [
    `- 蓝图知识判断（适用规约 ${appliedCount} 条、选中模式 ${selectedCount} 个${bpKnowledge?.problems?.length ? `；知识缺口：${bpKnowledge.problems.join('；')}` : '；结构零缺口'}）`,
  ];
  const computeDispatchInputs = (priorReviews) => {
    const latestReceived = [...priorReviews].reverse().find(r => r.received) ?? null;
    let prevRoundId = null, prevMergedRel = null, prevMergedSha = null, prevMergedDoc = null;
    let prevReplyRel = null, prevReplySha = null, effBefore = null, scopeFallbackReason = null;
    if (!forceFull && (beforeBlueprintPath || (latestReceived && (latestReceived.candidate_sha256 !== candSha || forceNew)))) {
      if (!latestReceived) {
        scopeFallbackReason = `尚无已收件历史轮次可作为累计底本，显式 --before ${posix(beforeBlueprintPath)} 不单独成立增量范围，已回退全量范围`;
      } else {
        const insp = inspectQuestioningRound(projectRoot, latestReceived, { requireReceived: true });
        if (!insp.ok) {
          scopeFallbackReason = `最近已收件轮次（round ${latestReceived.round_id ?? '?'}）证据校验未通过（${insp.problems.join('；')}），不跨过该轮回退更早轮次，已自动回退全量范围`;
        } else if (beforeBlueprintPath) {
          const explicitBeforeAbs = path.resolve(projectRoot, beforeBlueprintPath);
          const explicitBytes = fs.existsSync(explicitBeforeAbs) ? fs.readFileSync(explicitBeforeAbs) : null;
          const rawSha = explicitBytes ? sha256Hex(explicitBytes) : null;
          let matchedSha = rawSha === latestReceived.candidate_sha256;
          if (!matchedSha && explicitBytes) {
            const normBefore = normalizeBlueprintCandidate(native, YAML, explicitBytes);
            matchedSha = Boolean(normBefore.ok && normBefore.candSha === latestReceived.candidate_sha256);
          }
          if (!matchedSha) {
            scopeFallbackReason = `显式 --before ${posix(beforeBlueprintPath)}（${rawSha ? rawSha.slice(0, 12) : '缺失'}）与最近已收轮（round ${latestReceived.round_id ?? '?'}）受保护候选（${latestReceived.candidate_sha256.slice(0, 12)}）字节不一致，已自动回退全量范围`;
          } else {
            effBefore = insp.candidateAbs;
          }
        } else {
          effBefore = insp.candidateAbs;
        }
        if (insp.ok && effBefore) {
          prevMergedDoc = insp.mergedDoc;
          prevRoundId = latestReceived.round_id ?? null;
          prevMergedRel = posix(latestReceived.received.merged_path);
          prevMergedSha = latestReceived.received.merged_sha256;
          prevReplyRel = posix(latestReceived.report);
          prevReplySha = latestReceived.received.report_sha256;
        }
      }
    }
    const selected = (!forceFull && effBefore && prevMergedDoc)
      ? bq.selectQuestioningScopes(YAML.parse(fs.readFileSync(effBefore, 'utf-8')), draft, prevMergedDoc, changedDependencies, projectRoot)
      : [...bq.requiredQuestioningScopes(draft).keys()];
    const contentKey = sha256Hex(canonicalJson({ candidate_sha256: candSha, selected_scopes: [...selected].sort() }));
    const beforeRel = effBefore ? posix(path.isAbsolute(effBefore) ? path.relative(projectRoot, effBefore) : effBefore) : null;
    const inputFingerprint = sha256Hex(canonicalJson({ candidate_sha256: candSha, selected_scopes: [...selected].sort(), beforeRel, scopeFallbackReason, prevRoundId, prevMergedRel, prevMergedSha, prevReplyRel, prevReplySha, srcLines, ansLines }));
    return { prevRoundId, prevMergedRel, prevMergedSha, prevReplyRel, prevReplySha, scopeFallbackReason, selected, contentKey, beforeRel, inputFingerprint };
  };
  let rebuildReason = null;
  if (!forceNew && active && !active.superseded && active.candidate_sha256 === candSha) {
    const activeInsp = inspectQuestioningRound(projectRoot, active, { requireReceived: Boolean(active.received) });
    const prevBoundOk = !active.previous_merged_path || fileDigest(path.join(projectRoot, ...active.previous_merged_path.split('/'))) === active.previous_merged_sha256;
    if (activeInsp.ok && prevBoundOk) {
      const reuseInputs = computeDispatchInputs(qReviews.slice(0, -1));
      if (reuseInputs.inputFingerprint === active.input_fingerprint) {
        const prov = active.provider_label ?? null;
        if ((active.received?.blocker_count ?? 0) > 0) {
          return {
            ok: true, reused: false, received_blocked: true, pending_action: 'revise', round_id: active.round_id,
            task: active.task, reply: active.report, report_path: path.posix.basename(active.report),
            merged_path: active.received.merged_path, blocker_count: active.received.blocker_count,
            blockers: active.received.blocker_refs ?? [], candidate: active.candidate, review: active.review_projection,
            candidate_sha256: candSha, task_sha256: active.task_sha256, reader_guide_source_digest: guideDigest,
            selected_scopes: active.selected_scopes, contentKey: active.contentKey, received: active.received,
            provider: prov,
            message: `该候选最新质询（r${active.round_id}）已收件但仍有 ${active.received.blocker_count} 项 blocker，请按 ${active.report} / ${active.received.merged_path} 修订设计后再 --prepare（确需同稿重审请加 --new）`,
            ...(precheckWarnings.length ? { warnings: precheckWarnings } : {}),
            ...(active.previous_round_id !== undefined ? { previous_round_id: active.previous_round_id } : {}),
            ...(active.previous_merged_path ? { previous_merged_path: active.previous_merged_path, previous_merged_sha256: active.previous_merged_sha256 } : {}),
            ...(active.previous_reply_path ? { previous_reply_path: active.previous_reply_path, previous_reply_sha256: active.previous_reply_sha256 } : {}),
          };
        }
        if (active.received) {
          return {
            ok: true, reused: true, pending_action: 'admit', round_id: active.round_id, task: active.task, reply: active.report,
            report_path: path.posix.basename(active.report), candidate: active.candidate,
            review: active.review_projection, candidate_sha256: candSha, task_sha256: active.task_sha256,
            reader_guide_source_digest: guideDigest, selected_scopes: active.selected_scopes, contentKey: active.contentKey,
            provider: prov,
            admit_command: questioningAdmitCommand(cli, blueprintId),
            message: `该候选最新质询（r${active.round_id}）已通过且无阻断，请直接执行正式准入（禁止重派或重收）。`,
            ...(precheckWarnings.length ? { warnings: precheckWarnings } : {}),
            ...(active.previous_round_id !== undefined ? { previous_round_id: active.previous_round_id } : {}),
            ...(active.previous_merged_path ? { previous_merged_path: active.previous_merged_path, previous_merged_sha256: active.previous_merged_sha256 } : {}),
            ...(active.previous_reply_path ? { previous_reply_path: active.previous_reply_path, previous_reply_sha256: active.previous_reply_sha256 } : {}),
            received: active.received,
          };
        }
      }
    } else {
      const why = [...activeInsp.problems, ...(!prevBoundOk ? [`前置累计 ${active.previous_merged_path} 缺失或摘要不一致`] : [])].join('；');
      rebuildReason = `同候选既有轮次（round ${active.round_id}）原件校验失败（${why}），已保留原件并新建质询轮次`;
    }
  }
  const { prevRoundId, prevMergedRel, prevMergedSha, prevReplyRel, prevReplySha, scopeFallbackReason: rawFallback, selected, contentKey, beforeRel, inputFingerprint } = computeDispatchInputs(qReviews);
  const scopeFallbackReason = [rebuildReason, rawFallback].filter(Boolean).join('；') || null;
  fs.mkdirSync(roundDirAbs, { recursive: true });
  const taskRel = `${roundDirRel}/task.md`, replyRel = `${roundDirRel}/reply.md`;
  const roundId = qReviews.length + 1;
  const candWriteAbs = path.join(projectRoot, ...candidateRel.split('/'));
  fs.mkdirSync(path.dirname(candWriteAbs), { recursive: true });
  if (!fs.existsSync(candWriteAbs)) fs.writeFileSync(candWriteAbs, candBytes);
  fs.writeFileSync(path.join(projectRoot, ...reviewRel.split('/')), reviewMd, 'utf-8');
  const taskText = [
    `# 蓝图独立质询任务：${blueprintId} r${draft.revision ?? 1}（round ${roundId}）`, '',
    `- round_id: \`${roundId}\``,
    `- candidate_path: \`${candidateRel}\``, `- candidate_sha256: \`${candSha}\``,
    `- work_draft_path: \`${workDraftRel}\``, `- work_draft_sha256: \`${workDraftSha}\``,
    `- reader_guide_source_digest: \`${guideDigest}\``, `- candidate_review: \`${reviewRel}\``, `- candidate_review_sha256: \`${reviewProjSha}\``,
    `- reviewer_guide: \`${revRuleRel}\``,
    `- report_file_path: \`${replyRel}\``, `- receipt_report_path: \`reply.md\``, `- contentKey: \`${contentKey}\``,
    ...(beforeRel ? [`- before_candidate: \`${beforeRel}\``] : []),
    ...(prevRoundId !== null ? [`- previous_round_id: \`${prevRoundId}\``] : []),
    ...(prevMergedRel ? [`- previous_merged_path: \`${prevMergedRel}\`（sha256:${prevMergedSha}）`] : []),
    ...(prevReplyRel ? [`- previous_reply_path: \`${prevReplyRel}\`（sha256:${prevReplySha ?? '缺失'}）`] : []),
    ...(scopeFallbackReason ? [`- scope_fallback_reason: ${scopeFallbackReason}`] : []),
    ...(precheckWarnings.length ? [`- reader_guide_warnings: ${precheckWarnings.join('；')}`] : []),
    ...knowledgeSummary, '',
    '## 首读与定向回查顺序',
    '先从本轮采用原件找出用户发起、系统可能已经执行的动作。逐个判断哪一步可能只完成一部分，谁能确认，谁能恢复，哪些动作会让结果更坏。再对照设计和验收，把遗漏交回原决定人。复审优先核签发范围；发现具体可复现的区外新阻断，通过原生回件给位置、触发、后果和依据。',
    '1. 先直接读本轮采用原件（下表精确路径与 SHA-256）、当前有效人答与 `doc-refresh.md`，独立识别用户发起动作、系统已执行/部分生效动作、确认与恢复责任以及会恶化结果的禁做动作。',
    `2. 读本仓审查规程 \`${revRuleRel}\`，按写操作四态（明确成功 / 明确拒绝 / 部分副作用 / 结果未知与恢复责任）及外部/本端职责分界核对。`,
    `3. 再对照本轮 \`${candidateRel}\` 与同版评审投影 \`${reviewRel}\` 核实设计、业务边界、验收与已知未决，把遗漏或默认选边交回原决定人（${prevMergedRel ? `修订增量轮：累计真源 \`${prevMergedRel}\`、上轮回复 \`${prevReplyRel}\`，逐项复核原生选出的受影响 scopes；若发现区外可复现的新阻断，按原生阻断记明触发条件、后果与证据一并回报` : '全范围审查'}）。`,
    '4. 定向复核下表具体路径与 SHA-256 对应原件，同名异目录文件以精确相对路径与摘要区分。', '',
    '## 本轮采用原件清单', ...srcLines, '',
    '## 本轮有效人答与变更定位', ...ansLines, '',
    '## 质询指令与原生范围', ...bq.renderQuestioningResultInstructions(draft, providerLabel, selected), '',
    '## 回件要求', '只写唯一 `reply.md`（磁盘路径为上面的 `report_file_path`），禁止把完整报告贴入聊天；结束时仅返回四字段短回执 JSON（`report_path` 固定写 `reply.md`）：`{"status":"ok","report_path":"reply.md","sha256":"<sha256>","blocker_count":<N>}`',
  ].join('\n');
  fs.writeFileSync(path.join(projectRoot, ...taskRel.split('/')), `${taskText}\n`, 'utf-8');
  const taskSha = sha256Hex(fs.readFileSync(path.join(projectRoot, ...taskRel.split('/'))));
  for (const r of qReviews) r.superseded = true;
  if (pendingWithdrawal && active) {
    active.disposition = 'withdrawn';
    active.withdrawn = pendingWithdrawal;
  }
  const newRec = {
    kind: 'blueprint_questioning', round_id: roundId, task: taskRel, report: replyRel, candidate: candidateRel, review_projection: reviewRel, review_projection_sha256: reviewProjSha, candidate_sha256: candSha, work_draft_path: workDraftRel, work_draft_sha256: workDraftSha, provider_label: providerLabel, input_fingerprint: inputFingerprint, selected_scopes: selected, task_sha256: taskSha, contentKey,
    ...(beforeRel ? { before_candidate: beforeRel } : {}),
    ...(prevRoundId !== null ? { previous_round_id: prevRoundId } : {}),
    ...(prevMergedRel ? { previous_merged_path: prevMergedRel, previous_merged_sha256: prevMergedSha } : {}),
    ...(prevReplyRel ? { previous_reply_path: prevReplyRel, previous_reply_sha256: prevReplySha } : {}),
    ...(scopeFallbackReason ? { scope_fallback_reason: scopeFallbackReason } : {}),
    ...(rebuildReason ? { rebuild_reason: rebuildReason } : {}),
    prepared_at: nowIso(),
  };
  st.reviews = [...(Array.isArray(st.reviews) ? st.reviews : []), newRec];
  atomicWriteJson(path.join(featureDir, 'AR', 'story-src', 'state.json'), st);
  const freshState = resolveBlueprintQuestioningState(paths, st);
  return {
    ok: true, reused: false, pending_action: freshState.next_action, round_id: roundId, task: taskRel, reply: replyRel, report_path: 'reply.md', candidate: candidateRel, review: reviewRel, review_projection_sha256: reviewProjSha, candidate_sha256: candSha, work_draft_sha256: workDraftSha, task_sha256: taskSha, reader_guide_source_digest: guideDigest, selected_scopes: selected, contentKey,
    provider: providerLabel,
    message: freshState.reason,
    ...(freshState.next_action === 'wait_or_dispatch' ? { dispatch_prompt: questioningDispatchPrompt(newRec) } : {}),
    ...(freshState.next_action === 'receive' ? { receive_command: freshState.receive_command } : { replace_command: freshState.replace_command }),
    ...(freshState.invocation_check_guidance ? { invocation_check_guidance: freshState.invocation_check_guidance } : {}),
    ...(precheckWarnings.length ? { warnings: precheckWarnings } : {}),
    ...(prevRoundId !== null ? { previous_round_id: prevRoundId } : {}),
    ...(prevMergedRel ? { previous_merged_path: prevMergedRel, previous_merged_sha256: prevMergedSha } : {}),
    ...(prevReplyRel ? { previous_reply_path: prevReplyRel, previous_reply_sha256: prevReplySha } : {}),
    ...(scopeFallbackReason ? { scope_fallback_reason: scopeFallbackReason } : {}),
    ...(rebuildReason ? { rebuild_reason: rebuildReason } : {}),
  };
}

export function receiveQuestioning(projectRoot, blueprintId, { taskPath, completion, receipt, providerId, featureDir: explicitDir = null } = {}) {
  const featureDir = explicitDir ? path.resolve(explicitDir) : resolveFeatureRoot(projectRoot, blueprintId);
  const cli = resolveProjectPaths(projectRoot, blueprintId).cliCommand;
  let comp, rec;
  try { comp = typeof completion === 'string' ? JSON.parse(completion) : completion; } catch { throw new GateError('receive 拒绝：completion 不是合法 JSON'); }
  const receiptRaw = typeof receipt === 'string' ? receipt : JSON.stringify(receipt);
  const inv = String(comp?.invocation ?? '').trim();
  const normalizedProvider = String(providerId ?? '').trim();
  if (!inv || comp?.state !== 'completed') throw new GateError('receive 拒绝：调用未处于 completed 状态或缺少真实 invocation 标识');
  if (!normalizedProvider) throw new GateError('receive 拒绝：必须显式提供独立 providerId（禁止使用缺省值）');
  if (inv === normalizedProvider) throw new GateError(`receive 拒绝：invocation（${inv}）不得退化为静态 provider 标签`);
  try { rec = JSON.parse(receiptRaw); } catch { throw new GateError('receive 拒绝：receipt 不是合法 JSON'); }
  if (!taskPath) throw new GateError('receive 拒绝：必须传入签发任务路径 --task <path>');
  const taskRel = posix(path.isAbsolute(taskPath) ? path.relative(projectRoot, taskPath) : taskPath), st = loadStateSafe(projectRoot, blueprintId, featureDir);
  const qReviews = (st?.reviews ?? []).filter(r => r.kind === 'blueprint_questioning');
  const latestQ = qReviews.at(-1), pending = [...qReviews].reverse().find(r => r.task === taskRel);
  if (!pending) throw new GateError(`state.json 中找不到任务 ${taskRel}`);
  if (pending.superseded || (latestQ && pending !== latestQ)) throw new GateError(`质询任务已过期或被新派单取代（当前最新派单为 ${latestQ?.task ?? '无'}），拒绝接收旧轮任务 ${taskRel}`);
  if (pending.provider_label && normalizedProvider !== pending.provider_label) {
    throw new GateError(`receive 拒绝：--provider（${normalizedProvider}）与本轮签发独立提供者（${pending.provider_label}）不一致`);
  }
  const canonicalRel = posix(path.relative(projectRoot, path.join(featureDir, 'blueprint', 'component-blueprint.yaml')));
  const resolvePostReceiveNext = (blockerCount) => {
    const draftCheck = !pending.work_draft_path || pending.work_draft_path === canonicalRel
      ? isBlueprintWorkingDraftCurrentForRound(projectRoot, canonicalRel, pending)
      : isBlueprintWorkingDraftCurrentForRound(projectRoot, pending.work_draft_path, pending);
    const draftUnchanged = Boolean(draftCheck.current);
    if (!draftUnchanged) {
      return {
        admissible: false,
        draft_changed: true,
        next_action: 'prepare',
        next_command: `${cli} review --feature ${blueprintId} --prepare`,
        note: `工作稿 ${pending.work_draft_path || canonicalRel} 在 r${pending.round_id} 质询派发后已有新修改，须重新执行 review --prepare（禁止直接 --admit）`,
      };
    }
    if (blockerCount > 0) {
      return { admissible: false, draft_changed: false, next_action: 'revise', next_command: null };
    }
    return {
      admissible: true,
      draft_changed: false,
      next_action: 'admit',
      next_command: questioningAdmitCommand(cli, blueprintId),
    };
  };
  if (qReviews.some(r => r !== pending && (r.received?.invocation === inv || r.withdrawn?.completion?.invocation === inv))) {
    throw new GateError(`调用信号 ${inv} 已被既有派单受理，禁止跨轮复用旧完成通知`);
  }
  if (!pending.received) {
    const qState = resolveBlueprintQuestioningState(resolveProjectPaths(projectRoot, blueprintId), st);
    if (qState.latestBpQ === pending && !qState.integrity_ok) {
      throw new GateError(qState.reason);
    }
  }
  if (fileDigest(path.join(projectRoot, ...taskRel.split('/'))) !== pending.task_sha256) throw new GateError(`任务文件 ${taskRel} 已被改动`);
  const rawRecReportPath = posix(String(rec.report_path ?? '').trim()).replace(/^\.\//, '');
  const expectedRel = posix(pending.report), expectedBase = path.posix.basename(expectedRel);
  const reportPathMatches = rawRecReportPath === expectedBase || rawRecReportPath === expectedRel;
  if (rec.status !== 'ok' || !reportPathMatches || !/^[0-9a-f]{64}$/.test(String(rec.sha256 ?? '')) || !Number.isInteger(rec.blocker_count) || rec.blocker_count < 0) {
    throw new GateError(`回执字段不合要求（status 须为 ok、report_path 须为 ${expectedBase} 或本轮精确路径 ${expectedRel}、sha256 为 64 位小写 hex、blocker_count 为非负整数）`);
  }
  const replyFull = path.join(projectRoot, ...pending.report.split('/'));
  if (!fs.existsSync(replyFull)) throw new GateError(`找不到质询报告：${pending.report}`);
  const replyBytes = fs.readFileSync(replyFull), replySha = sha256Hex(replyBytes);
  if (replySha !== rec.sha256) throw new GateError(`报告 ${pending.report} 实际字节 SHA 与回执不一致`);
  const candBytes = fs.readFileSync(path.join(projectRoot, ...pending.candidate.split('/')));
  if (sha256Hex(candBytes) !== pending.candidate_sha256) throw new GateError(`候选 ${pending.candidate} 摘要不一致`);
  if (pending.received) {
    const native = loadNative(projectRoot), draft = native.require('yaml').parse(candBytes.toString('utf-8')), bq = native.module('scripts/utils/blueprint-questioning.ts');
    if (normalizedProvider === draft?.review_summary?.authored_by) throw new GateError(`质询者 providerId「${normalizedProvider}」必须独立于作者`);
    const parsed = bq.parseIndependentQuestioningOutput(replyBytes.toString('utf-8'));
    const reportBlockers = (parsed?.items ?? []).filter(i => i.disposition === 'blocker').length;
    if (Number(rec.blocker_count) !== reportBlockers) {
      throw new GateError(`短回执 blocker_count=${rec.blocker_count} 与报告原文实际 blocker 数 ${reportBlockers} 不符`);
    }
    if (pending.received.invocation === inv && pending.received.report_sha256 === rec.sha256 && (!pending.received.provider_id || pending.received.provider_id === normalizedProvider)) {
      const insp = inspectQuestioningRound(projectRoot, pending, { requireReceived: true });
      if (!insp.ok) throw new GateError(`既有收件记录原件校验失败（${insp.problems.join('；')}），拒绝幂等放行`);
      const mCount = pending.received.merged_blocker_count ?? pending.received.blocker_count;
      const post = resolvePostReceiveNext(mCount);
      return {
        ok: true, idempotent: true, received: true, admissible: post.admissible,
        next_action: post.next_action,
        next_command: post.next_command,
        ...(post.draft_changed ? { draft_changed: true } : {}),
        ...(post.note ? { note: post.note } : {}),
        blockers: pending.received.blocker_refs, blocker_count: mCount,
        report_blocker_count: pending.received.report_blocker_count ?? pending.received.blocker_count,
        merged_blocker_count: mCount,
        questioning: insp.mergedDoc, merged_path: pending.received.merged_path, report_sha256: replySha, candidate_sha256: pending.candidate_sha256,
      };
    }
    throw new GateError(`该派单 ${taskRel} 已接收过报告，拒绝覆写首报`);
  }
  const repCheck = inspectQuestioningReportReceivability(projectRoot, pending, {
    providerId: normalizedProvider,
    preloadedCandidateBytes: candBytes,
    preloadedReplyBytes: replyBytes,
  });
  if (repCheck.draft && normalizedProvider === repCheck.draft?.review_summary?.authored_by) {
    throw new GateError(`质询者 providerId「${normalizedProvider}」必须独立于作者`);
  }
  if (!repCheck.ok) {
    throw new GateError(`质询报告未满足原生合同校验，拒绝收件（未写入 merged-questioning.json 与 state.json）：\n- ${repCheck.problems.join('\n- ')}`);
  }
  const { merged, blockers, reportBlockers } = repCheck;
  if (Number(rec.blocker_count) !== reportBlockers) {
    throw new GateError(`短回执 blocker_count=${rec.blocker_count} 与报告原文实际 blocker 数 ${reportBlockers} 不符`);
  }
  const mergedRel = `${path.posix.dirname(pending.task)}/merged-questioning.json`, mergedFull = path.join(projectRoot, ...mergedRel.split('/'));
  atomicWriteJson(mergedFull, merged);
  const mergedSha = fileDigest(mergedFull);
  pending.received = {
    invocation: inv, report_sha256: rec.sha256, merged_path: mergedRel, merged_sha256: mergedSha, provider_id: normalizedProvider,
    blocker_count: blockers.length, report_blocker_count: reportBlockers, merged_blocker_count: blockers.length,
    blocker_refs: blockers.map(b => b.scope_ref), received_at: nowIso(),
  };
  atomicWriteJson(path.join(featureDir, 'AR', 'story-src', 'state.json'), st);
  const post = resolvePostReceiveNext(blockers.length);
  return {
    ok: true, idempotent: false, received: true, admissible: post.admissible,
    next_action: post.next_action,
    next_command: post.next_command,
    ...(post.draft_changed ? { draft_changed: true } : {}),
    ...(post.note ? { note: post.note } : {}),
    blockers: pending.received.blocker_refs, blocker_count: blockers.length,
    report_blocker_count: reportBlockers, merged_blocker_count: blockers.length,
    questioning: merged, merged_path: mergedRel, report_sha256: replySha, candidate_sha256: pending.candidate_sha256,
  };
}

export function admitAndPublishBlueprint(projectRoot, blueprintId, { candidatePath = null, bumpRevision = true, featureDir: explicitDir = null } = {}) {
  const native = loadNative(projectRoot), YAML = native.require('yaml'), featureDir = explicitDir ? path.resolve(explicitDir) : resolveFeatureRoot(projectRoot, blueprintId);
  const st = loadStateSafe(projectRoot, blueprintId, featureDir);
  const latestQ = [...(st.reviews ?? [])].reverse().find(r => r.kind === 'blueprint_questioning' && !r.superseded)
    ?? [...(st.reviews ?? [])].reverse().find(r => r.kind === 'blueprint_questioning');
  if (!latestQ) throw new GateError('尚未派发并接收独立质询任务，拒绝绕过质询准入');
  if (latestQ.superseded) throw new GateError(`最新质询轮次（r${latestQ.round_id}）已作废/撤回，请重新派发并接收新轮次后再准入`);
  const canonicalFull = path.join(featureDir, 'blueprint', 'component-blueprint.yaml'), candFull = candidatePath ? path.resolve(projectRoot, candidatePath) : path.join(projectRoot, ...latestQ.candidate.split('/'));
  if (!fs.existsSync(candFull)) throw new GateError(`找不到蓝图候选：${posix(path.relative(projectRoot, candFull))}`);
  const rawCandBytes = fs.readFileSync(candFull);
  let candSha = sha256Hex(rawCandBytes);
  if (latestQ.candidate_sha256 !== candSha) {
    const normCand = normalizeBlueprintCandidate(native, YAML, rawCandBytes);
    if (normCand.ok && normCand.candSha === latestQ.candidate_sha256) candSha = normCand.candSha;
  }
  if (latestQ.candidate_sha256 !== candSha) throw new GateError(`候选 ${posix(path.relative(projectRoot, candFull))}（${candSha.slice(0, 12)}）与最新已派发质询候选（${latestQ.candidate_sha256.slice(0, 12)}）不匹配`);
  const canonicalRel = posix(path.relative(projectRoot, canonicalFull));
  if (!candidatePath && latestQ.work_draft_path === canonicalRel && fs.existsSync(canonicalFull)) {
    const draftState = isBlueprintWorkingDraftCurrentForRound(projectRoot, canonicalRel, latestQ);
    if (!draftState.current) {
      throw new GateError(`工作稿 ${canonicalRel} 在 r${latestQ.round_id} 质询后已有新修改，拒绝用旧快照覆盖当前工作稿；请重新执行 review --prepare`);
    }
  }
  if (!latestQ.received) throw new GateError(`最新质询任务 ${latestQ.task} 尚未通过 --receive 收件，拒绝准入`);
  const roundInsp = inspectQuestioningRound(projectRoot, latestQ, { requireReceived: true });
  if (!roundInsp.ok) throw new GateError(`最新质询轮次证据校验未通过，拒绝准入：\n- ${roundInsp.problems.join('\n- ')}`);
  if (latestQ.received.blocker_count > 0) throw new GateError(`存在未闭环质询 blocker（${(latestQ.received.blocker_refs ?? []).join('、')}）`);

  const projFull = path.join(featureDir, 'blueprint', 'component-blueprint.review.md');
  const curCanonSha = fileDigest(canonicalFull), curProjSha = fileDigest(projFull);
  if (st.blueprint?.candidate_sha256 === candSha && st.blueprint?.task_sha256 === latestQ.task_sha256 && st.blueprint?.report_sha256 === latestQ.received.report_sha256
    && curCanonSha && st.blueprint.artifact_sha256 === `sha256:${curCanonSha}` && curProjSha && st.blueprint.projection_sha256 === curProjSha) {
    return { ok: true, idempotent: true, revision: st.blueprint.revision, artifact_sha256: st.blueprint.artifact_sha256, admission: st.blueprint.admission, projection: { path: posix(path.relative(projectRoot, projFull)), status: 'unchanged' }, reconciliation: st.blueprint.reconciliation, units: st.blueprint.units };
  }

  const draft = YAML.parse(fs.readFileSync(candFull, 'utf-8'));
  const mergedQ = roundInsp.mergedDoc;
  draft.review_summary = { ...(draft.review_summary ?? {}), questioning: mergedQ };
  const qBlockers = native.module('scripts/utils/blueprint-questioning.ts').independentQuestioningBlockers(draft);
  if (qBlockers.length) throw new GateError(`存在未闭环质询 blocker：${qBlockers.map(b => b.scope_ref).join('、')}`);
  const probs = [...validateOperationOutcomes(projectRoot, draft), ...blueprintKnowledge(projectRoot, draft).problems];
  if (probs.length) throw new GateError(`蓝图校验失败：\n- ${probs.join('\n- ')}`);
  const existingCanon = fs.existsSync(canonicalFull) ? fs.readFileSync(canonicalFull) : null, existingCanonSha = existingCanon ? sha256Hex(existingCanon) : null;
  const oldBp = existingCanon ? YAML.parse(existingCanon.toString('utf-8')) : null;
  if (oldBp && bumpRevision && Number.isInteger(oldBp.revision) && Number(draft.revision) <= oldBp.revision) draft.revision = oldBp.revision + 1;
  else draft.revision ??= 1;
  const repair = native.module('scripts/utils/design-repair-unattended.ts');
  repair.refreshBlueprintFingerprints(draft);
  const adm = repair.writeBackAdmission(draft, { projectRoot, canonicalPath: canonicalFull });
  const issues = native.module('scripts/utils/component-blueprint-validator.ts').validateComponentBlueprint(draft, { projectRoot, canonicalPath: canonicalFull }).filter(i => i.severity === 'BLOCKER');
  if (issues.length || adm.status !== 'pass') throw new GateError(`原生蓝图校验未过（admission=${adm.status}）：${issues.map(i => `${i.id}(${i.path}): ${i.message}`).join('；')}`);

  const prep = native.module('scripts/utils/change-unit-design-preparation.ts');
  const cuIds = native.module('scripts/utils/change-unit-path.ts').enumerateCanonicalChangeUnitIds(projectRoot, blueprintId);
  const locks = cuIds.length ? prep.acquireBlueprintWriteLocks(projectRoot, blueprintId, cuIds) : null;
  if (locks && 'busy' in locks) throw new GateError(`已绑定 CU 写锁正忙，拒绝发布：${locks.busy}`);
  let reconciliation = { bumped: [], skipped: [] };
  try {
    if (existingCanonSha && fileDigest(canonicalFull) !== existingCanonSha) throw new GateError('持锁后检测到 canonical 已被其他写入方改动，中止发布');
    const tmp = path.join(path.dirname(canonicalFull), `.${path.basename(canonicalFull)}.${process.pid}.tmp`);
    fs.mkdirSync(path.dirname(canonicalFull), { recursive: true });
    fs.writeFileSync(tmp, Buffer.from(YAML.stringify(draft), 'utf-8'));
    fs.renameSync(tmp, canonicalFull);
    if (locks) reconciliation = prep.reconcileHeldBlueprintRefs(projectRoot, blueprintId, locks);
  } finally {
    if (locks && typeof locks.release === 'function') locks.release();
  }
  const verified = native.module('scripts/check-component-blueprint.ts').checkCanonicalComponentBlueprint(projectRoot, blueprintId);
  const vBlockers = verified.issues.filter(i => i.severity === 'BLOCKER');
  if (vBlockers.length) throw new GateError(`发布后复验失败：${vBlockers.map(i => i.message).join('；')}`);
  const pub = native.module('scripts/utils/blueprint-review-materialization.ts').materializeBlueprintReview(projectRoot, blueprintId);
  const canonBytesAfter = fs.readFileSync(canonicalFull), revInputs = native.module('scripts/utils/blueprint-review-inputs.ts').collectBlueprintReviewInputs(projectRoot, { canonicalPath: canonicalFull, bytes: canonBytesAfter, artifactSha256: verified.artifactSha256, blueprint: verified.blueprint });
  const units = (revInputs.units ?? []).map(u => ({ id: u.id, binding: u.binding, owner_revision: u.unit?.component_blueprint_ref?.revision ?? null, errors: u.errors ?? [] }));
  const projSha = fileDigest(projFull);
  st.blueprint = { candidate_sha256: candSha, contentKey: latestQ.contentKey, task: latestQ.task, task_sha256: latestQ.task_sha256, report: latestQ.report, report_sha256: latestQ.received.report_sha256, admitted_round_id: latestQ.round_id, admitted_task_sha256: latestQ.task_sha256, admitted_reply_sha256: latestQ.received.report_sha256, revision: verified.blueprint.revision, artifact_sha256: verified.artifactSha256, projection_sha256: projSha, admission: verified.blueprint.review_summary?.admission, reconciliation, units, admitted_at: nowIso() };
  atomicWriteJson(path.join(featureDir, 'AR', 'story-src', 'state.json'), st);
  return { ok: true, idempotent: false, revision: verified.blueprint.revision, artifact_sha256: verified.artifactSha256, admission: verified.blueprint.review_summary?.admission, projection: pub, reconciliation, source_gaps: revInputs.sourceGaps ?? [], units };
}
