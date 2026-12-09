/** Human confirmation gates, Q&A (`state.json`), 4-state `operation_outcomes`, Maison feedback & interactive questioning/admission bridge, and `flowProblems`. */
import * as fs from 'node:fs';
import * as path from 'node:path';
import { fileURLToPath } from 'node:url';
import { loadNative, readBlueprint } from '../../../../hooks/shared/framework-access.mjs';
import { blueprintKnowledge } from '../../../../hooks/shared/knowledge-application.mjs';
import { featureRoot as resolveFeatureRoot, readJsonOrNull } from '../../../../hooks/shared/paths.mjs';
import { atomicWriteJson, canonicalJson, computeMaterialBasisFromDoc, loadStateForFeature, materialGateState, resolveProjectPaths, sha256Hex } from './next-driver.mjs';
import { queryFlowStatus } from './flow/client.mjs';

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
  if (featureDir) paths.statePath = path.join(featureDir, 'AR', 'story-src', 'state.json');
  const res = loadStateForFeature(paths);
  if (!res.ok) throw new GateError(res.error?.observed || 'state.json 无法读取');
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

export function prepareMaterialGate(projectRoot, feature, { missing = [], why = '', featureDir: explicitDir = null } = {}) {
  const featureDir = explicitDir ? path.resolve(explicitDir) : resolveFeatureRoot(projectRoot, feature);
  const { options } = loadContractRules(), mat = readJsonOrNull(path.join(featureDir, 'AR', 'story-src', 'materials.json')), basis = computeMaterialBasisFromDoc(mat);
  if (!basis) throw new GateError('尚未生成 AR/story-src/materials.json，先执行 import');
  const st = loadStateSafe(projectRoot, feature, featureDir);
  const paths = { ...resolveProjectPaths(projectRoot, feature), materialsPath: path.join(featureDir, 'AR', 'story-src', 'materials.json'), statePath: path.join(featureDir, 'AR', 'story-src', 'state.json') };
  const gs = materialGateState(paths, st, mat);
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
  const curBasis = id.startsWith('materials') ? computeMaterialBasis(featureDir) : st.pending_question?.basis;
  const dup = st.answers.find(a => a.id === id && a.basis === basis && a.choice === choice && a.reply === reply);
  if (dup && (!id.startsWith('materials') || (curBasis && basis === curBasis))) {
    return { ok: true, idempotent: true, answer: dup, gate: st.gate ?? null, ...(id === 'delivery-target' ? { delivery: st.delivery ?? null } : {}) };
  }
  if (!curBasis || basis !== curBasis) throw new GateError(`问答基线不匹配（传入 ${basis}，当前 ${curBasis ?? '无'}）`);
  const pq = st.pending_question;
  if (!pq || pq.id !== id || pq.basis !== basis) throw new GateError(`问答未签发或已失效：传入 id=${id}（当前待答：${pq?.id ?? '无'}）`);
  const allowed = pq.options?.length ? pq.options : options;
  const okChoice = pq.options?.length ? allowed.some(o => (o.key ?? o) === choice) : (allowed.some(o => o.key === choice) || optionKeys.has(choice));
  if (allowed.length && !okChoice) throw new GateError(`非法选择「${choice}」`);
  const record = { id, basis, ...(pq.stage ? { stage: pq.stage } : {}), question: pq.question ?? id, options: allowed.map(o => o.key ?? o), choice, reply, received_at: nowIso() };
  st.answers.push(record);
  const optObj = options.find(o => o.key === choice);
  if (id.startsWith('materials')) st.gate = optObj?.request ? { id, basis, decision: choice, pending_supplement: true } : { id, basis, decision: choice };
  if (id === 'delivery-target') st.delivery = { target: choice, decision: choice, decided_at: nowIso() };
  delete st.pending_question;
  atomicWriteJson(path.join(featureDir, 'AR', 'story-src', 'state.json'), st);
  return { ok: true, idempotent: false, answer: record, gate: st.gate ?? null, ...(id === 'delivery-target' ? { delivery: st.delivery ?? null } : {}) };
}

export function prepareDeliveryGate(projectRoot, feature, { explicitDir = null } = {}) {
  const paths = resolveProjectPaths(projectRoot, feature);
  const featureDir = explicitDir ? path.resolve(explicitDir) : paths.featureRoot;
  const st = loadStateSafe(projectRoot, feature, featureDir);
  if (st.delivery?.target) return { ok: true, pending: false, delivery: st.delivery };
  const basis = sha256Hex(canonicalJson({ feature: paths.feature, source: paths.source, story_sha256: st.story?.story_sha256 ?? null }));
  if (st.pending_question?.id === 'delivery-target' && st.pending_question.basis === basis) {
    return { ok: true, pending: true, question: st.pending_question, basis };
  }
  const options = paths.source === 'system'
    ? [
      { key: 'submit', label: '送审归档：把已登记正式 Story 提交需求系统（publish --archive）' },
      { key: 'pause', label: '只交本地 Story：停在已登记正式 Story 终点，不写需求系统也不启 CU' },
      { key: 'implement', label: '本地交付并继续 CU 施工（S6）' },
    ]
    : [
      { key: 'pause', label: '只交本地 Story：停在已登记正式 Story 终点，不启 CU' },
      { key: 'implement', label: '继续后续 CU 施工（S6）' },
    ];
  st.pending_question = {
    id: 'delivery-target',
    stage: 'S5',
    basis,
    question: paths.source === 'system'
      ? `系统单 ${paths.feature} 已完成成文登记，请选择本次交付去向：${options.map(o => `${o.key}=${o.label}`).join(' / ')}`
      : `本地单 ${paths.feature} 已完成成文登记，请选择本次交付去向：${options.map(o => `${o.key}=${o.label}`).join(' / ')}`,
    options,
    recommended: paths.source === 'system' ? 'submit' : 'pause',
    created_at: nowIso(),
  };
  atomicWriteJson(path.join(featureDir, 'AR', 'story-src', 'state.json'), st);
  return { ok: true, pending: true, question: st.pending_question, basis };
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

export function validateOperationOutcomes(projectRoot, blueprint) {
  const native = loadNative(projectRoot), lite = native.module('scripts/utils/lite-json-schema.ts');
  const schema = readJsonStrict(KA_SCHEMA_FILE, 'knowledge-application.schema.json');
  const addrIndex = native.module('scripts/utils/blueprint-addressing.ts').stableAddressIndex(blueprint);
  const problems = [], validArrays = [], validNodes = new Set();
  for (const [i, c] of (blueprint?.contracts ?? []).entries()) if (c?.operation_outcomes !== undefined) { validNodes.add(c); validArrays.push({ list: c.operation_outcomes, owner: `contract:${c.contract_id}`, loc: `contracts[${i}]` }); }
  const rtView = (blueprint?.design_views ?? []).find(v => v?.view_id === 'runtime') ?? blueprint?.design_views?.runtime;
  for (const [i, f] of (rtView?.runtime_data_flows ?? []).entries()) for (const [j, m] of (f?.mutations ?? []).entries()) if (m?.operation_outcomes !== undefined) { validNodes.add(m); validArrays.push({ list: m.operation_outcomes, owner: `view:runtime/flow:${f.flow_id}#${m.mutation_id}`, loc: `runtime_data_flows[${i}].mutations[${j}]` }); }
  for (const [i, d] of (blueprint?.decisions_and_gaps?.decisions ?? []).entries()) if (d?.operation_outcomes !== undefined) {
    const tgt = String(d?.target_ref ?? '');
    if (!/^view:[^/]+\/node:[^/]+$/.test(tgt) || !addrIndex.has(tgt)) problems.push(`decisions[${i}]（${d.decision_id}）：单数 target_ref「${tgt || '缺失'}」须指向存在的 view:<v>/node:<n>`);
    validNodes.add(d); validArrays.push({ list: d.operation_outcomes, owner: `decision:${d.decision_id}`, loc: `decisions[${i}]` });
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
  for (const { list, owner, loc } of validArrays) {
    for (const v of lite.validateLiteSchema(list, { $ref: '#/$defs/operationOutcomes' }, schema)) problems.push(`${loc}.operation_outcomes ${v.path}：${v.message}`);
    if (!Array.isArray(list)) continue;
    for (const op of list) {
      if (!op?.operation_id) continue;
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

function collectReaderSources(projectRoot, featureDir, draft) {
  const mat = readJsonOrNull(path.join(featureDir, 'AR', 'story-src', 'materials.json'));
  const featRel = posix(path.relative(projectRoot, featureDir)), srcLines = [], seen = new Set();
  const addRef = (label, relOrProj) => {
    const clean = String(relOrProj ?? '').split('#')[0].trim();
    if (!clean || seen.has(clean)) return;
    seen.add(clean);
    const abs = path.isAbsolute(clean) ? clean : path.resolve(projectRoot, clean);
    srcLines.push(`- ${label}：\`${clean}\`（sha256:${fileDigest(abs) ?? '缺失'}）`);
  };
  for (const it of draft?.discovery?.inputs?.current_scope_items ?? []) addRef(`需求条目 ${it.item_id}（${it.kind}）`, it.source_ref);
  for (const it of mat?.items ?? []) {
    if (it.reading?.path) addRef(`${it.id}@v${it.version} 阅读稿`, `${featRel}/${it.reading.path}`);
    if (it.source?.path) addRef(`${it.id}@v${it.version} 原件（来源 ${it.source.inbox_path ?? it.source.path}）`, `${featRel}/${it.source.path}`);
    if (it.adopted?.stable_draft) addRef(`${it.id}@v${it.version} 聚合定稿`, `${featRel}/${it.adopted.stable_draft}`);
  }
  const stPath = path.join(featureDir, 'AR', 'story-src', 'state.json'), st = readJsonOrNull(stPath), ansLines = [];
  const activeGateId = st?.gate?.id, answers = st?.answers ?? [];
  for (const [i, a] of answers.entries()) {
    const isCur = a.id === activeGateId && a.basis === st?.gate?.basis && i === answers.length - 1;
    ansLines.push(`- ${isCur ? '【当前有效】' : '【历史已替换】'} \`${a.id}\`（basis=${a.basis}，choice=${a.choice}，received=${a.received_at}）：${a.reply}`);
  }
  return {
    srcLines: srcLines.length ? srcLines : ['- （未见已导入材料或作用域来源）'],
    ansLines: ansLines.length ? ansLines : ['- （本轮尚无有效人答记录）'],
  };
}

export function prepareQuestioning(projectRoot, blueprintId, { candidatePath = null, beforeBlueprintPath = null, previousReplyPath = null, changedDependencies = [], forceFull = false, forceNew = false, providerLabel = 'independent-reviewer', featureDir: explicitDir = null } = {}) {
  const native = loadNative(projectRoot), YAML = native.require('yaml'), featureDir = explicitDir ? path.resolve(explicitDir) : resolveFeatureRoot(projectRoot, blueprintId);
  const canonicalFull = path.join(featureDir, 'blueprint', 'component-blueprint.yaml'), candFull = candidatePath ? path.resolve(projectRoot, candidatePath) : canonicalFull;
  if (!fs.existsSync(candFull)) throw new GateError(`找不到蓝图候选：${posix(path.relative(projectRoot, candFull))}`);
  const candBytes = fs.readFileSync(candFull), draft = YAML.parse(candBytes.toString('utf-8')), candSha = sha256Hex(candBytes);
  const qDirRel = `${posix(path.posix.dirname(posix(path.relative(projectRoot, canonicalFull))))}/questioning/${candSha.slice(0, 16)}`;
  fs.mkdirSync(path.join(projectRoot, ...qDirRel.split('/')), { recursive: true });
  const guideDigest = native.module('scripts/utils/blueprint-reader-guide.ts').computeBlueprintReaderGuideSourceDigest(draft);
  const bq = native.module('scripts/utils/blueprint-questioning.ts');
  const reviewInputs = native.module('scripts/utils/blueprint-review-inputs.ts').collectBlueprintReviewInputs(projectRoot, { canonicalPath: canonicalFull, bytes: candBytes, artifactSha256: `sha256:${candSha}`, blueprint: draft });
  const reviewMd = native.module('scripts/utils/blueprint-review-projection.ts').renderBlueprintReviewMarkdown(draft, `sha256:${candSha}`, reviewInputs, { projectRoot, canonicalPath: canonicalFull });
  const selected = (!forceFull && beforeBlueprintPath && previousReplyPath && fs.existsSync(path.resolve(projectRoot, beforeBlueprintPath)) && fs.existsSync(path.resolve(projectRoot, previousReplyPath)))
    ? bq.selectQuestioningScopes(YAML.parse(fs.readFileSync(path.resolve(projectRoot, beforeBlueprintPath), 'utf-8')), draft, bq.parseIndependentQuestioningOutput(fs.readFileSync(path.resolve(projectRoot, previousReplyPath), 'utf-8')), changedDependencies, projectRoot)
    : [...bq.requiredQuestioningScopes(draft).keys()];
  const candidateRel = `${qDirRel}/candidate.yaml`, reviewRel = `${qDirRel}/review.md`;
  const contentKey = sha256Hex(canonicalJson({ candidate_sha256: candSha, selected_scopes: [...selected].sort() }));
  const st = loadStateSafe(projectRoot, blueprintId, featureDir);
  const qReviews = (st.reviews ?? []).filter(r => r.kind === 'blueprint_questioning');
  const prevRel = previousReplyPath ? posix(path.isAbsolute(previousReplyPath) ? path.relative(projectRoot, previousReplyPath) : previousReplyPath) : null;
  const prevSha = prevRel ? fileDigest(path.resolve(projectRoot, prevRel)) : null;
  const { srcLines, ansLines } = collectReaderSources(projectRoot, featureDir, draft);
  const inputFingerprint = sha256Hex(canonicalJson({ candidate_sha256: candSha, selected_scopes: [...selected].sort(), providerLabel, prevRel, prevSha, srcLines, ansLines }));
  const active = qReviews.at(-1);
  if (!forceNew && active && !active.superseded && active.candidate_sha256 === candSha && active.input_fingerprint === inputFingerprint
    && fileDigest(path.join(projectRoot, ...active.task.split('/'))) === active.task_sha256) {
    return {
      ok: true, reused: true, round_id: active.round_id, task: active.task, reply: active.report, candidate: active.candidate,
      review: active.review_projection, candidate_sha256: candSha, task_sha256: active.task_sha256,
      reader_guide_source_digest: guideDigest, selected_scopes: active.selected_scopes, contentKey: active.contentKey,
      ...(active.received ? { received: active.received } : {}),
    };
  }
  const sameCandCount = qReviews.filter(r => r.candidate_sha256 === candSha).length;
  let roundDirRel = qDirRel;
  if (sameCandCount > 0) {
    let idx = sameCandCount + 1;
    while (fs.existsSync(path.join(projectRoot, ...`${qDirRel}/r${idx}`.split('/')))) idx += 1;
    roundDirRel = `${qDirRel}/r${idx}`;
    fs.mkdirSync(path.join(projectRoot, ...roundDirRel.split('/')), { recursive: true });
  }
  const taskRel = `${roundDirRel}/task.md`, replyRel = `${roundDirRel}/reply.md`;
  const roundId = qReviews.length + 1;
  fs.writeFileSync(path.join(projectRoot, ...candidateRel.split('/')), candBytes);
  fs.writeFileSync(path.join(projectRoot, ...reviewRel.split('/')), reviewMd, 'utf-8');
  const taskText = [
    `# 蓝图独立质询任务：${blueprintId} r${draft.revision ?? 1}（round ${roundId}）`, '',
    `- round_id: \`${roundId}\``,
    `- candidate_path: \`${candidateRel}\``, `- candidate_sha256: \`${candSha}\``,
    `- reader_guide_source_digest: \`${guideDigest}\``, `- candidate_review: \`${reviewRel}\``,
    `- reply_path: \`${replyRel}\``, `- contentKey: \`${contentKey}\``,
    ...(prevRel ? [`- previous_reply_path: \`${prevRel}\`（sha256:${prevSha ?? '缺失'}）`] : []), '',
    '## 首读与定向回查顺序',
    `1. 先完整阅读 \`${reviewRel}\`（同版人读评审投影，含变化摘要、依赖及待查线索）。`,
    `2. 对照本轮采用原件与当前有效人答核实业务边界、写操作四态与已知未决（${prevRel ? `修订轮请同时核对前轮回复 \`${prevRel}\`` : '首轮全范围审查'}）。`,
    '3. 定向打开下表具体路径与 SHA-256 对应原件复核，同名异目录文件以精确相对路径与摘要区分。', '',
    '## 本轮采用原件清单', ...srcLines, '',
    '## 本轮有效人答与变更定位', ...ansLines, '',
    '## 质询指令与原生范围', ...bq.renderQuestioningResultInstructions(draft, providerLabel, selected), '',
    '## 回件要求', '写唯一 `reply.md` 并在结束时返回 ≤200 UTF-8 字节短回执：`{"status":"ok","report_path":"reply.md","sha256":"<sha256>","blocker_count":<N>}`',
  ].join('\n');
  fs.writeFileSync(path.join(projectRoot, ...taskRel.split('/')), `${taskText}\n`, 'utf-8');
  const taskSha = sha256Hex(fs.readFileSync(path.join(projectRoot, ...taskRel.split('/'))));
  for (const r of qReviews) r.superseded = true;
  st.reviews = [...(Array.isArray(st.reviews) ? st.reviews : []), { kind: 'blueprint_questioning', round_id: roundId, task: taskRel, report: replyRel, candidate: candidateRel, review_projection: reviewRel, candidate_sha256: candSha, input_fingerprint: inputFingerprint, selected_scopes: selected, task_sha256: taskSha, contentKey, ...(prevRel ? { previous_reply_path: prevRel, previous_reply_sha256: prevSha } : {}), prepared_at: nowIso() }];
  atomicWriteJson(path.join(featureDir, 'AR', 'story-src', 'state.json'), st);
  return { ok: true, reused: false, round_id: roundId, task: taskRel, reply: replyRel, candidate: candidateRel, review: reviewRel, candidate_sha256: candSha, task_sha256: taskSha, reader_guide_source_digest: guideDigest, selected_scopes: selected, contentKey };
}

export function receiveQuestioning(projectRoot, blueprintId, { taskPath, completion, receipt, providerId, previousReplyPath = null, featureDir: explicitDir = null } = {}) {
  const featureDir = explicitDir ? path.resolve(explicitDir) : resolveFeatureRoot(projectRoot, blueprintId);
  const comp = typeof completion === 'string' ? JSON.parse(completion) : completion, receiptRaw = typeof receipt === 'string' ? receipt : JSON.stringify(receipt);
  if (!comp?.invocation || comp.state !== 'completed') throw new GateError('receive 拒绝：调用未处于 completed 状态或缺少 invocation 标识');
  if (Buffer.byteLength(receiptRaw, 'utf-8') > 200) throw new GateError('receive 拒绝：短回执超过 200 UTF-8 bytes');
  if (!String(providerId ?? '').trim()) throw new GateError('receive 拒绝：必须显式提供独立 providerId（禁止使用缺省值）');
  const rec = JSON.parse(receiptRaw), taskRel = posix(path.isAbsolute(taskPath) ? path.relative(projectRoot, taskPath) : taskPath), st = loadStateSafe(projectRoot, blueprintId, featureDir);
  const qReviews = (st?.reviews ?? []).filter(r => r.kind === 'blueprint_questioning');
  const latestQ = qReviews.at(-1), pending = [...qReviews].reverse().find(r => r.task === taskRel);
  if (!pending) throw new GateError(`state.json 中找不到任务 ${taskRel}`);
  if (pending.superseded || (latestQ && pending !== latestQ)) throw new GateError(`质询任务已过期或被新派单取代（当前最新派单为 ${latestQ?.task ?? '无'}），拒绝接收旧轮任务 ${taskRel}`);
  if (qReviews.some(r => r !== pending && r.received?.invocation === comp.invocation)) {
    throw new GateError(`调用信号 ${comp.invocation} 已被既有派单受理，禁止跨轮复用旧完成通知`);
  }
  if (fileDigest(path.join(projectRoot, ...taskRel.split('/'))) !== pending.task_sha256) throw new GateError(`任务文件 ${taskRel} 已被改动`);
  if (rec.status !== 'ok' || rec.report_path !== path.posix.basename(pending.report) || !/^[0-9a-f]{64}$/.test(String(rec.sha256 ?? ''))) throw new GateError('回执字段不合要求');
  const replyFull = path.join(projectRoot, ...pending.report.split('/'));
  if (!fs.existsSync(replyFull)) throw new GateError(`找不到质询报告：${pending.report}`);
  const replyBytes = fs.readFileSync(replyFull), replySha = sha256Hex(replyBytes);
  if (replySha !== rec.sha256) throw new GateError(`报告 ${pending.report} 实际字节 SHA 与回执不一致`);
  if (pending.received) {
    if (pending.received.invocation === comp.invocation && pending.received.report_sha256 === rec.sha256 && fs.existsSync(path.join(projectRoot, ...pending.received.merged_path.split('/')))) {
      return { ok: true, idempotent: true, blockers: pending.received.blocker_refs, blocker_count: pending.received.blocker_count, questioning: readJsonStrict(path.join(projectRoot, ...pending.received.merged_path.split('/')), pending.received.merged_path), merged_path: pending.received.merged_path, report_sha256: replySha, candidate_sha256: pending.candidate_sha256 };
    }
    throw new GateError(`该派单 ${taskRel} 已接收过报告，拒绝覆写首报`);
  }
  const candBytes = fs.readFileSync(path.join(projectRoot, ...pending.candidate.split('/')));
  if (sha256Hex(candBytes) !== pending.candidate_sha256) throw new GateError(`候选 ${pending.candidate} 摘要不一致`);
  const native = loadNative(projectRoot), draft = native.require('yaml').parse(candBytes.toString('utf-8')), bq = native.module('scripts/utils/blueprint-questioning.ts');
  if (providerId === draft?.review_summary?.authored_by) throw new GateError(`质询者 providerId「${providerId}」必须独立于作者`);
  const parsed = bq.parseIndependentQuestioningOutput(replyBytes.toString('utf-8')), signed = bq.readSignedQuestioningScopes(fs.readFileSync(path.join(projectRoot, ...taskRel.split('/')), 'utf-8').split(/\r?\n/));
  const prevPath = previousReplyPath ?? pending.previous_reply_path ?? null;
  const prevQ = prevPath && fs.existsSync(path.resolve(projectRoot, prevPath)) ? bq.parseIndependentQuestioningOutput(fs.readFileSync(path.resolve(projectRoot, prevPath), 'utf-8')) : draft?.review_summary?.questioning;
  const cache = new Map();
  const merged = bq.mergeIndependentQuestioningResult(draft, parsed, providerId, prevQ, pending.selected_scopes, { path: pending.report, sha256: rec.sha256 }, signed, {
    projectRoot, readSignedFile: f => (cache.has(f) ? cache.get(f) : cache.set(f, fs.existsSync(path.resolve(projectRoot, f)) ? fs.readFileSync(path.resolve(projectRoot, f), 'utf-8') : null).get(f)),
  });
  const blockers = (merged.items ?? []).filter(i => i.disposition === 'blocker');
  if (rec.blocker_count !== undefined && Number(rec.blocker_count) !== blockers.length) throw new GateError(`短回执 blocker_count=${rec.blocker_count} 与报告实际 blocker 数 ${blockers.length} 不符`);
  const mergedRel = `${path.posix.dirname(pending.task)}/merged-questioning.json`, mergedFull = path.join(projectRoot, ...mergedRel.split('/'));
  atomicWriteJson(mergedFull, merged);
  const mergedSha = fileDigest(mergedFull);
  pending.received = { invocation: comp.invocation, report_sha256: rec.sha256, merged_path: mergedRel, merged_sha256: mergedSha, provider_id: providerId, blocker_count: blockers.length, blocker_refs: blockers.map(b => b.scope_ref), received_at: nowIso() };
  atomicWriteJson(path.join(featureDir, 'AR', 'story-src', 'state.json'), st);
  return { ok: true, idempotent: false, blockers: pending.received.blocker_refs, blocker_count: blockers.length, questioning: merged, merged_path: mergedRel, report_sha256: replySha, candidate_sha256: pending.candidate_sha256 };
}

export function admitAndPublishBlueprint(projectRoot, blueprintId, { candidatePath = null, bumpRevision = true, featureDir: explicitDir = null } = {}) {
  const native = loadNative(projectRoot), YAML = native.require('yaml'), featureDir = explicitDir ? path.resolve(explicitDir) : resolveFeatureRoot(projectRoot, blueprintId);
  const st = loadStateSafe(projectRoot, blueprintId, featureDir);
  const latestQ = [...(st.reviews ?? [])].reverse().find(r => r.kind === 'blueprint_questioning');
  if (!latestQ) throw new GateError('尚未派发并接收独立质询任务，拒绝绕过质询准入');
  const canonicalFull = path.join(featureDir, 'blueprint', 'component-blueprint.yaml'), candFull = candidatePath ? path.resolve(projectRoot, candidatePath) : path.join(projectRoot, ...latestQ.candidate.split('/'));
  if (!fs.existsSync(candFull)) throw new GateError(`找不到蓝图候选：${posix(path.relative(projectRoot, candFull))}`);
  const candSha = sha256Hex(fs.readFileSync(candFull));
  if (latestQ.candidate_sha256 !== candSha) throw new GateError(`候选 ${posix(path.relative(projectRoot, candFull))}（${candSha.slice(0, 12)}）与最新已派发质询候选（${latestQ.candidate_sha256.slice(0, 12)}）不匹配`);
  if (!latestQ.received) throw new GateError(`最新质询任务 ${latestQ.task} 尚未通过 --receive 收件，拒绝准入`);
  if (fileDigest(path.join(projectRoot, ...latestQ.report.split('/'))) !== latestQ.received.report_sha256) throw new GateError(`质询报告 ${latestQ.report} 盘面字节与收件记录不一致`);
  if (fileDigest(path.join(projectRoot, ...latestQ.received.merged_path.split('/'))) !== latestQ.received.merged_sha256) throw new GateError(`已合并质询 ${latestQ.received.merged_path} 盘面字节不一致`);
  if (latestQ.received.blocker_count > 0) throw new GateError(`存在未闭环质询 blocker（${(latestQ.received.blocker_refs ?? []).join('、')}）`);

  const projFull = path.join(featureDir, 'blueprint', 'component-blueprint.review.md');
  const curCanonSha = fileDigest(canonicalFull), curProjSha = fileDigest(projFull);
  if (st.blueprint?.candidate_sha256 === candSha && st.blueprint?.task_sha256 === latestQ.task_sha256 && st.blueprint?.report_sha256 === latestQ.received.report_sha256
    && curCanonSha && st.blueprint.artifact_sha256 === `sha256:${curCanonSha}` && curProjSha && st.blueprint.projection_sha256 === curProjSha) {
    return { ok: true, idempotent: true, revision: st.blueprint.revision, artifact_sha256: st.blueprint.artifact_sha256, admission: st.blueprint.admission, projection: { path: posix(path.relative(projectRoot, projFull)), status: 'unchanged' }, reconciliation: st.blueprint.reconciliation, units: st.blueprint.units };
  }

  const draft = YAML.parse(fs.readFileSync(candFull, 'utf-8'));
  const mergedQ = readJsonStrict(path.join(projectRoot, ...latestQ.received.merged_path.split('/')), latestQ.received.merged_path);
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
    if (existingCanon && bumpRevision) {
      const snap = path.join(featureDir, 'blueprint', '.backups', `component-blueprint.r${oldBp?.revision ?? 0}.yaml`);
      fs.mkdirSync(path.dirname(snap), { recursive: true });
      if (!fs.existsSync(snap)) fs.writeFileSync(snap, existingCanon);
    }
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

export function flowProblems(featureRoot, materials = null) {
  const stPath = path.join(featureRoot, 'AR', 'story-src', 'state.json'), flowPath = path.join(featureRoot, 'AR', 'story-src', 'story-flow.json');
  let rules; try { rules = loadContractRules(); } catch (err) { return [err.message]; }
  if (fs.existsSync(stPath)) {
    const st = readJsonOrNull(stPath);
    if (!st || st.schema !== 1) return [`AR/story-src/state.json：读不出或 schema=${st?.schema} 非 1`];
    const gs = materialGateState({ ...resolveProjectPaths(path.resolve(featureRoot, '..', '..', '..'), path.basename(featureRoot)), materialsPath: path.join(featureRoot, 'AR', 'story-src', 'materials.json'), statePath: stPath }, st);
    if (gs.pendingSupplement) return ['AR/story-src/state.json：等待补充材料放入 inbox/ 并重新确认'];
    if (!gs.confirmed) return ['AR/story-src/state.json：本轮材料还没按当前基线完成人答确认'];
    return rules.optionKeys.has(st.gate.decision) ? [] : [`AR/story-src/state.json：gate.decision「${st.gate.decision}」非法`];
  }
  if (!fs.existsSync(flowPath)) return [];
  const flow = readJsonOrNull(flowPath);
  if (!flow) return ['AR/story-src/story-flow.json：不是合法 JSON'];
  if (flow.schema !== rules.schema) return [`AR/story-src/story-flow.json：schema=${flow.schema} 与当前 ${rules.schema} 不符`];
  const problems = [], rounds = Array.isArray(flow.rounds) ? flow.rounds : [];
  if (!rounds.length) problems.push('AR/story-src/story-flow.json：没有任何轮次记录');
  if (flow.split !== undefined) problems.push('AR/story-src/story-flow.json：含已退役字段 split');
  rounds.forEach((r, i) => {
    const w = `第 ${i + 1} 轮`;
    if (!String(r?.materials?.digest ?? '')) problems.push(`${w}：缺 materials.digest`);
    if (i === rounds.length - 1) {
      const p = r?.positioning;
      if (!String(p?.scope_text ?? '').trim()) problems.push(`${w}：缺 positioning.scope_text`);
      else if (!Array.isArray(p?.sr_related_ars) || p.sr_related_ars.some(x => String(x?.ar ?? '').trim() === path.basename(featureRoot))) problems.push(`${w}：positioning.sr_related_ars 非法`);
    }
    if (r?.scope_options !== undefined) problems.push(`${w}：含已退役字段 scope_options`);
    if (!Array.isArray(r?.gates)) { problems.push(`${w}：缺 gates`); return; }
    for (const [j, d] of r.gates.entries()) {
      const at = `${w}第 ${j + 1} 条`;
      if (!rules.gates.has(d?.gate)) problems.push(`${at} gate 非法`);
      if (!Array.isArray(d?.options) || !d.options.length) problems.push(`${at} 缺 options`);
      else if (!d.options.some(o => String(o?.key ?? '').trim() === String(d?.chosen ?? '').trim())) problems.push(`${at} 的 chosen「${d?.chosen}」不在 options 里`);
      if (d?.by !== 'human' || !String(d?.ask_id ?? '').trim() || !String(d?.reply ?? '').trim()) problems.push(`${at} 不是一笔完整的人签`);
      if (d?.gate === 'material_scope' && !rules.optionKeys.has(d?.chosen)) problems.push(`${at} material_scope chosen 非法`);
    }
    const seen = new Set();
    for (const [j, a] of (r?.answers ?? []).entries()) {
      const missAns = ['ask_id', 'item_id', 'question', 'options', 'reply', 'at', 'source_ref'].filter(k => (k === 'options' ? !Array.isArray(a?.[k]) : !String(a?.[k] ?? '').trim()));
      if (missAns.length) problems.push(`${w}第 ${j + 1} 条设计问答记录缺 ${missAns.join('、')}`);
      const badAns = ['target_ref', 'source_revision', 'mapped_by'].filter(f => a?.[f] !== undefined);
      if (badAns.length) problems.push(`${w}第 ${j + 1} 条设计问答含非法旧字段 ${badAns.join('、')}`);
      const k = `${a?.ask_id ?? ''}/${a?.item_id ?? ''}`;
      if (seen.has(k)) problems.push(`${w}第 ${j + 1} 条问答重复：${k}`);
      seen.add(k);
    }
  });
  if (!['gathering', 'story_written'].includes(String(flow.status ?? ''))) problems.push(`AR/story-src/story-flow.json：status 非法`);
  const st = materials ?? queryFlowStatus(path.resolve(featureRoot, '..', '..', '..'), path.basename(featureRoot), { timeoutMs: 120000, materialsOnly: true, featureDir: featureRoot });
  if (st?.error) problems.push(st.error);
  else if (typeof st?.data?.material_confirmed !== 'boolean') problems.push('story_flow.py status --materials 缺少 material_confirmed');
  else if (!st.data.material_confirmed) problems.push('本轮材料还没确认');
  return problems;
}
