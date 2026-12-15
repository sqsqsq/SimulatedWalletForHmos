/**
 * Story 单一状态推进器与只读 status 快速通道（`AR/story-src/state.json` 唯一写入者）。
 * - `readStatus` 严格只读：纯 Node，不加载 ts-node、不写盘、不记 usage；
 * - 遇仅存旧版 `AR/story-src/story-flow.json` 且无 `state.json` 时拒收并提示旧版收口或重新 init；
 * - `driveNext` 幂等建骨架与 `state.json`（schema: 1），每次只输出一张五槽任务卡。
 */
import * as crypto from 'node:crypto';
import * as fs from 'node:fs';
import * as path from 'node:path';
import { fileURLToPath } from 'node:url';
import { featureRoot } from '../../../../hooks/shared/paths.mjs';
import {
  currentDisposition, cuProgression, inspectScopeCandidate, loadNative, phaseActionState, phaseEvidence, readBlueprint,
  readFeature, resolveFeatureArtifact, verifyReusedScope,
} from '../../../../hooks/shared/framework-access.mjs';
import { inspectStoryQualificationReadOnly, isAdmittedBlueprintCurrentOrEquivalent, storyReceiveCommand, summarizeAuthoringInputs } from './review.mjs';
import { derivePublishState } from './publish.mjs';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const INBOX_README_TEMPLATE = path.join(path.resolve(__dirname, '..', '..'), 'templates', 'inbox-readme.md');
const VALID_FEATURE_RE = /^[A-Za-z0-9][A-Za-z0-9._:-]*$/;
const _INVENTORY_CACHE = new Map();

function loadArtifactOwnerIndex(n) {
  const cached = _INVENTORY_CACHE.get(n.frameworkRoot);
  if (cached) return cached;
  const byKey = new Map();
  const byPhase = new Map();
  const addMapping = (key, ownerPhase, canonicalRel) => {
    const k = String(key ?? '').trim().replace(/\\/g, '/');
    if (!k) return;
    if (!byKey.has(k)) byKey.set(k, { ownerPhase, canonicalRel });
  };
  try {
    const { readYamlFile } = n.module('scripts/utils/yaml.ts');
    const { loadFeatureContracts, phaseContractIndex } = n.module('scripts/utils/skill-contract.ts');
    const invPath = path.join(n.frameworkRoot, 'specs', 'artifact-schemas', 'inventory.yaml');
    const inv = fs.existsSync(invPath) ? readYamlFile(invPath) : null;
    const contracts = loadFeatureContracts(n.frameworkRoot);
    const pIdx = phaseContractIndex(contracts);
    const idToPhase = new Map();
    for (const [ph, contract] of pIdx.entries()) {
      const list = [];
      for (const artId of contract?.produces ?? []) {
        idToPhase.set(artId, ph);
        list.push(artId);
      }
      byPhase.set(ph, list);
    }
    for (const art of inv?.artifacts ?? []) {
      const artId = art?.id;
      const pathsList = Array.isArray(art?.paths) ? art.paths : (art?.path ? [art.path] : []);
      const canonical = String(pathsList[0] ?? artId ?? '').replace(/\\/g, '/');
      const inferredPhase = idToPhase.get(artId)
        || (canonical.includes('/') ? canonical.split('/')[0] : (artId === 'acceptance.yaml' ? 'spec' : ['contracts.yaml', 'use-cases.yaml'].includes(artId) ? 'plan' : null));
      if (artId && inferredPhase) {
        addMapping(artId, inferredPhase, canonical);
        for (const p of pathsList) {
          addMapping(p, inferredPhase, canonical);
          addMapping(path.posix.basename(String(p).replace(/\\/g, '/')), inferredPhase, canonical);
        }
      }
    }
  } catch {}
  const fallback = {
    'spec/spec.md': 'spec', 'spec.md': 'spec', 'acceptance.yaml': 'spec',
    'spec/ui-spec.yaml': 'spec', 'ui-spec.yaml': 'spec', 'spec/ref-elements.yaml': 'spec', 'ref-elements.yaml': 'spec', 'spec/asset-manifest.yaml': 'spec', 'asset-manifest.yaml': 'spec',
    'plan/plan.md': 'plan', 'plan.md': 'plan', 'contracts.yaml': 'plan', 'use-cases.yaml': 'plan', 'plan/visual-parity.yaml': 'plan', 'visual-parity.yaml': 'plan',
    'review/review-report.md': 'review', 'review-report.md': 'review',
    'coding/upstream-issues.md': 'coding', 'upstream-issues.md': 'coding',
    'ut/testability-audit.md': 'ut', 'testability-audit.md': 'ut', 'ut/mock-plan.yaml': 'ut', 'mock-plan.yaml': 'ut', 'ut/reports/coverage-evidence.json': 'ut', 'coverage-evidence.json': 'ut',
    'testing/test-plan.md': 'testing', 'test-plan.md': 'testing', 'testing/test-report.md': 'testing', 'test-report.md': 'testing',
  };
  for (const [k, ph] of Object.entries(fallback)) addMapping(k, ph, k);
  const res = { byKey, byPhase };
  _INVENTORY_CACHE.set(n.frameworkRoot, res);
  return res;
}

const KNOWN_PHASES = new Set(['spec', 'plan', 'coding', 'review', 'ut', 'testing']);

function inferOwnerPhaseForDeliverable(item, idx, fRes, reusedPhases, phaseRequiredOutputs) {
  const norm = String(item ?? '').trim().replace(/\\/g, '/');
  if (!norm || KNOWN_PHASES.has(norm)) return null;
  const hit = idx.byKey.get(norm) || idx.byKey.get(path.posix.basename(norm));
  if (hit?.ownerPhase) return hit.ownerPhase;
  for (const [ph, reqOuts] of phaseRequiredOutputs.entries()) {
    if (reqOuts.some(r => String(r).replace(/\\/g, '/') === norm || path.posix.basename(String(r)) === path.posix.basename(norm))) return ph;
  }
  const seg = norm.split('/')[0];
  if (KNOWN_PHASES.has(seg)) return seg;
  const activeChain = [...(fRes?.phase_chain ?? []), ...(reusedPhases ?? [])];
  if (/^0\d-[^/]+\/.*\.(ets|ts|js)$/i.test(norm) && activeChain.includes('coding')) return 'coding';
  return null;
}

function isFileLikeDeliverable(item, idx, root, cuFid) {
  const norm = String(item ?? '').trim().replace(/\\/g, '/');
  if (!norm || KNOWN_PHASES.has(norm)) return false;
  if (idx.byKey.has(norm) || idx.byKey.has(path.posix.basename(norm))) return true;
  if (/\.(md|yaml|yml|json|ets|ts|js)$/i.test(norm)) return true;
  try {
    const res = resolveFeatureArtifact(root, cuFid, norm);
    return Boolean(res?.canonicalRel);
  } catch {
    return false;
  }
}

/** Per-deliverable native verification replacing file-existence fallback (`openableForCu`). */
function verifyCuDeliverables(root, cuFid, { fRes = null, comp = null, disp = null, reused = null } = {}) {
  const n = loadNative(root);
  const { featurePhaseReportsDir } = n.module('config.ts');
  const { evidenceEntryMatchesCurrentFile, loadPhaseEvidenceManifest } = n.module('scripts/utils/phase-evidence-manifest.ts');
  const idx = loadArtifactOwnerIndex(n);
  const chain = Array.isArray(fRes?.phase_chain) ? fRes.phase_chain : [];
  const reusedPhases = Array.isArray(reused?.phases)
    ? reused.phases
    : (Array.isArray(fRes?.reused_phases) ? fRes.reused_phases.map(r => (typeof r === 'string' ? r : r?.phase)).filter(Boolean) : []);
  const allScopePhases = [...new Set([...chain, ...reusedPhases])];

  const phaseRequiredOutputs = new Map();
  for (const ph of KNOWN_PHASES) {
    try {
      const fr = readFeature(root, cuFid, ph);
      if (Array.isArray(fr?.required_outputs) && fr.required_outputs.length) {
        phaseRequiredOutputs.set(ph, fr.required_outputs);
      }
    } catch {}
  }

  const candidateItems = [];
  const addCandidate = (v) => {
    const s = String(v ?? '').trim();
    if (s && !candidateItems.includes(s)) candidateItems.push(s);
  };
  for (const item of fRes?.requested_results ?? []) addCandidate(item);
  for (const item of comp?.requested_results ?? []) addCandidate(item);
  for (const item of reused?.requested_results ?? []) addCandidate(item);
  for (const ph of allScopePhases) {
    for (const outItem of phaseRequiredOutputs.get(ph) ?? []) addCandidate(outItem);
  }

  const gaps = [];
  const verified = [];
  const fileItems = [];
  for (const item of candidateItems) {
    if (KNOWN_PHASES.has(item)) {
      gaps.push(`requested_results 含裸阶段名 \`${item}\`，必须使用真实交付物或可核结果而非阶段名`);
      continue;
    }
    if (isFileLikeDeliverable(item, idx, root, cuFid)) fileItems.push(item);
  }

  const phasesNeeded = new Set(allScopePhases);
  const itemOwners = new Map();
  for (const item of fileItems) {
    const owner = inferOwnerPhaseForDeliverable(item, idx, fRes, reusedPhases, phaseRequiredOutputs);
    itemOwners.set(item, owner);
    if (owner) phasesNeeded.add(owner);
  }

  const phaseVerify = new Map();
  const phasesArr = [...phasesNeeded];
  const evAll = phasesArr.length ? phaseEvidence(root, cuFid, phasesArr) : { status: 'ok', results: [] };
  for (const ph of phasesArr) {
    const phaseGaps = [];
    const manifestLoaded = loadPhaseEvidenceManifest(n.root, cuFid, ph);
    if (!manifestLoaded?.manifest) {
      phaseGaps.push(`阶段 ${ph} 缺少 phase-evidence-manifest.json`);
    } else if (!manifestLoaded.integrityOk) {
      phaseGaps.push(`阶段 ${ph} manifest 完整性校验失败（${(manifestLoaded.integrityErrors ?? []).join('；') || 'integrity_error'}）`);
    }
    const evRow = Array.isArray(evAll?.results) ? evAll.results.find(r => r?.phase === ph) : null;
    if (evAll?.status !== 'ok' || !evRow || evRow.verdict !== 'fresh') {
      phaseGaps.push(`阶段 ${ph} phaseEvidence=${evRow?.verdict ?? evAll?.status ?? 'missing'}`);
    }
    let summaryData = null;
    try {
      const sPath = path.join(featurePhaseReportsDir(n.root, cuFid, ph, n.frameworkRoot), 'summary.json');
      if (fs.existsSync(sPath)) summaryData = JSON.parse(fs.readFileSync(sPath, 'utf8'));
    } catch { summaryData = null; }
    if (!summaryData || summaryData.verdict !== 'PASS') {
      phaseGaps.push(`阶段 ${ph} summary.json 缺失或 verdict=${summaryData?.verdict ?? 'missing'}`);
    } else if ((summaryData.closure_status !== undefined && !['closed', 'reused'].includes(summaryData.closure_status)) || summaryData.closed === false) {
      phaseGaps.push(`阶段 ${ph} summary.json 尚未闭合（closure_status=${summaryData.closure_status ?? 'open'}）`);
    }
    const actSt = phaseActionState(root, cuFid, ph);
    if (actSt.has_verifier_request && (!actSt.verifier_ok || actSt.verifier_verdict !== 'PASS')) {
      phaseGaps.push(`阶段 ${ph} verifier 尚未通过（verdict=${actSt.verifier_verdict ?? 'missing'}）`);
    }
    const outputMap = new Map();
    for (const ent of manifestLoaded?.manifest?.outputs ?? []) {
      const np = String(ent?.path ?? '').replace(/\\/g, '/');
      if (np) outputMap.set(np, ent);
    }
    phaseVerify.set(ph, { ok: phaseGaps.length === 0, gaps: phaseGaps, outputMap });
  }

  for (const item of fileItems) {
    const owner = itemOwners.get(item);
    let resolvedArt = null;
    let absFile = null;
    let relFile = null;
    try {
      resolvedArt = resolveFeatureArtifact(root, cuFid, item);
      if (resolvedArt?.relPath) {
        relFile = resolvedArt.relPath.replace(/\\/g, '/');
        absFile = resolvedArt.actualPath || path.resolve(n.root, relFile);
      }
    } catch {}
    if (!relFile) {
      const norm = String(item).replace(/\\/g, '/');
      const candAbs = path.resolve(n.root, norm);
      if (fs.existsSync(candAbs)) {
        absFile = candAbs;
        relFile = path.relative(n.root, candAbs).replace(/\\/g, '/');
      }
    }
    if (!absFile || !fs.existsSync(absFile) || (resolvedArt && !resolvedArt.exists)) {
      gaps.push(`交付物缺失：${item}`);
      continue;
    }
    if (!owner) {
      gaps.push(`交付物 ${relFile || item} 无法归属到已验证阶段`);
      continue;
    }
    const pv = phaseVerify.get(owner);
    if (!pv?.ok) {
      gaps.push(`交付物 ${relFile} 未通过阶段 ${owner} 验证：${(pv?.gaps ?? []).join('；')}`);
      continue;
    }
    const isFeatureDoc = Boolean(resolvedArt);
    if (isFeatureDoc) {
      const recEnt = pv.outputMap.get(relFile);
      if (!recEnt) {
        gaps.push(`交付物 ${relFile} 未被阶段 ${owner} 的 phase-evidence-manifest outputs 收录`);
        continue;
      }
      if (!evidenceEntryMatchesCurrentFile(n.root, recEnt, cuFid)) {
        gaps.push(`交付物 ${relFile} 与阶段 ${owner} manifest outputs 摘要不一致（stale/tampered）`);
        continue;
      }
    }
    if (relFile && !verified.includes(relFile)) verified.push(relFile);
  }

  for (const ph of allScopePhases) {
    const pv = phaseVerify.get(ph);
    if (pv && !pv.ok) {
      for (const g of pv.gaps) if (!gaps.includes(g)) gaps.push(g);
    }
  }

  if (!chain.length) {
    if (!reused?.complete) {
      for (const r of reused?.reasons ?? ['空链复用结果未通过 verifyReusedScope']) if (!gaps.includes(r)) gaps.push(r);
    }
    if (disp?.status === 'ok' && disp.completion_blocking?.length) {
      for (const b of disp.completion_blocking) {
        const msg = b?.detail || `${b?.phase ?? 'scope'}:${b?.code ?? 'blocked'}`;
        if (!gaps.includes(msg)) gaps.push(msg);
      }
    }
    if (!verified.length && !candidateItems.length) {
      gaps.push('空链 CU 缺少可验证的交付物或复用证明，禁止仅凭目录或状态判 satisfied');
    }
  } else {
    const dispOk = Boolean(disp?.status === 'ok' && disp.completion_eligible && !(disp.completion_blocking?.length));
    if (!dispOk) {
      const reasons = (disp?.completion_blocking ?? []).map(b => b?.detail || `${b?.phase ?? 'scope'}:${b?.code ?? 'blocked'}`).filter(Boolean);
      for (const r of (reasons.length ? reasons : ['currentDisposition 尚未允许完成收口'])) if (!gaps.includes(r)) gaps.push(r);
    }
  }
  return { verified, gaps, file_count: fileItems.length };
}

export function sha256Hex(bufOrText) { return crypto.createHash('sha256').update(bufOrText).digest('hex'); }

export function canonicalJson(value) {
  if (Array.isArray(value)) return `[${value.map(canonicalJson).join(',')}]`;
  if (value && typeof value === 'object') {
    return `{${Object.keys(value).sort().map(k => `${JSON.stringify(k)}:${canonicalJson(value[k])}`).join(',')}}`;
  }
  return JSON.stringify(value);
}

export function failResult(filePath, rule, observed, action) { return { ok: false, error: { path: filePath, rule, observed, action } }; }

export function atomicWriteJson(filePath, doc) {
  fs.mkdirSync(path.dirname(filePath), { recursive: true });
  const tmp = path.join(path.dirname(filePath), `.${path.basename(filePath)}.${process.pid}.${Date.now()}.tmp`);
  let fd = null;
  try {
    fd = fs.openSync(tmp, 'wx');
    fs.writeSync(fd, `${JSON.stringify(doc, null, 2)}\n`, null, 'utf8');
    fs.fsyncSync(fd);
    fs.closeSync(fd);
    fd = null;
    fs.renameSync(tmp, filePath);
  } finally {
    if (fd !== null) try { fs.closeSync(fd); } catch {}
    try { if (fs.existsSync(tmp)) fs.unlinkSync(tmp); } catch {}
  }
}

export function resolveProjectPaths(projectRoot, feature) {
  const root = path.resolve(projectRoot || '.');
  let featuresDir = 'doc/features', extensionDir = 'doc/extensions', configError = null;
  const cfgPath = path.join(root, 'framework.config.json');
  if (fs.existsSync(cfgPath)) {
    try {
      const cfg = JSON.parse(fs.readFileSync(cfgPath, 'utf8'));
      const clean = s => s.trim().replace(/\\/g, '/').replace(/^\/+|\/+$/g, '');
      if (typeof cfg?.paths?.features_dir === 'string' && cfg.paths.features_dir.trim()) featuresDir = clean(cfg.paths.features_dir);
      if (typeof cfg?.paths?.extension_dir === 'string' && cfg.paths.extension_dir.trim()) extensionDir = clean(cfg.paths.extension_dir);
    } catch (e) { configError = String(e?.message ?? e); }
  }
  const fRel = `${featuresDir}/${feature}`;
  const featureRoot = path.join(root, ...fRel.split('/'));
  const srcDir = path.join(featureRoot, 'AR', 'story-src');
  return {
    root, feature, source: String(feature).startsWith('AR') ? 'system' : 'local', featuresDir, extensionDir,
    cliCommand: `node ${extensionDir}/devops/base/skills/story/scripts/core/story-cli.mjs`,
    configError, featureRel: fRel, featureRoot, srcDir,
    inboxDir: path.join(featureRoot, 'inbox'), inboxReadmePath: path.join(featureRoot, 'inbox', 'README.md'),
    statePath: path.join(srcDir, 'state.json'), stateRel: `${fRel}/AR/story-src/state.json`,
    legacyFlowPath: path.join(srcDir, 'story-flow.json'), legacyFlowRel: `${fRel}/AR/story-src/story-flow.json`,
    materialsPath: path.join(srcDir, 'materials.json'), materialsRel: `${fRel}/AR/story-src/materials.json`,
    fetchedPath: path.join(srcDir, 'fetched.json'), fetchedRel: `${fRel}/AR/story-src/fetched.json`,
    materializationPath: path.join(featureRoot, 'blueprint', 'requirement-source-materialization.json'),
    blueprintPath: path.join(featureRoot, 'blueprint', 'component-blueprint.yaml'),
    reviewProjectionPath: path.join(featureRoot, 'blueprint', 'component-blueprint.review.md'),
    storyPath: path.join(featureRoot, 'AR', 'story.md'), publishPath: path.join(srcDir, 'publish.json'),
  };
}

function readJsonSafe(filePath) {
  if (!fs.existsSync(filePath)) return { exists: false, data: null, error: null };
  try { return { exists: true, data: JSON.parse(fs.readFileSync(filePath, 'utf8').replace(/^\uFEFF/, '')), error: null }; } catch (e) {
    return { exists: true, data: null, error: String(e?.message ?? e) };
  }
}

export function loadStateForFeature(paths) {
  if (!VALID_FEATURE_RE.test(String(paths.feature || ''))) {
    return failResult('feature', 'invalid_feature_id', String(paths.feature || ''), '提供合法需求编号（字母或数字开头，仅含字母数字 . _ : -）');
  }
  if (paths.configError) return failResult('framework.config.json', 'invalid_framework_config', paths.configError, '修复 framework.config.json 后重试');
  const st = readJsonSafe(paths.statePath);
  if (!st.exists && fs.existsSync(paths.legacyFlowPath)) {
    return failResult(paths.legacyFlowRel, 'legacy_2x_flow_unsupported', '检测到旧版 AR/story-src/story-flow.json 且无新 state.json',
      '请在旧版完成收口，或清理旧状态文件后用 story-cli next 重新初始化（原文件已保留）');
  }
  if (st.error) return failResult(paths.stateRel, 'corrupt_state_json', st.error, '恢复合法 AR/story-src/state.json 或重新初始化');
  if (st.exists && (st.data?.schema !== 1 || st.data?.feature !== paths.feature)) {
    return failResult(paths.stateRel, 'invalid_state_schema', `schema=${String(st.data?.schema)} feature=${String(st.data?.feature)}`,
      '确保 AR/story-src/state.json 具有 schema: 1 且 feature 与当前编号一致');
  }
  return { ok: true, exists: st.exists, state: st.data };
}

export function computeMaterialBasisFromDoc(mat) {
  if (!mat) return null;
  if (mat.schema === 1 && Array.isArray(mat.items)) {
    const adopted = mat.items.filter(i => i.kind !== 'answer').map(i => [i.id, i.version, i.sha256]);
    return sha256Hex(canonicalJson({ digest: mat.digest ?? '', adopted }));
  }
  return null;
}

export function materialGateState(paths, state, matData = undefined) {
  const mat = matData !== undefined ? matData : readJsonSafe(paths.materialsPath).data;
  const items = Array.isArray(mat?.items) ? mat.items : [];
  const hasMat = Boolean(mat && mat.schema === 1 && items.length);
  const basis = computeMaterialBasisFromDoc(mat);
  const hasSystem = paths.source === 'system' || items.some(i => i.kind === 'system' || (i.adopted?.components ?? []).some(c => String(c).startsWith('system:')));
  const gate = state?.gate, answers = Array.isArray(state?.answers) ? state.answers : [];
  const sameBasis = Boolean(gate?.basis && (basis === null || gate.basis === basis));
  const confirmed = Boolean(gate?.id && gate?.decision && !gate?.pending_supplement
    && answers.some(a => a.id === gate.id && a.basis === gate.basis && a.choice === gate.decision));
  const pendingSupplement = Boolean(!confirmed && sameBasis && gate?.pending_supplement);
  return { mat, hasMat, basis, hasSystem, pendingSupplement, confirmed };
}

export function reviewAnswersSubset(state) {
  return (Array.isArray(state?.answers) ? state.answers : []).filter(
    a => a?.stage !== 'S5' && a?.stage !== 'update' && !String(a?.id ?? '').startsWith('update-materials-')
      && a?.id !== 'archive-overwrite' && a?.id !== 'restore-overwrite',
  );
}

export function unchangedRows(text) {
  const lines = String(text ?? '').split(/\r?\n/);
  const idx = lines.findIndex(l => /^#{2,4}\s+.*不变项/.test(l));
  if (idx < 0) return 0;
  const rows = [];
  for (const l of lines.slice(idx + 1)) {
    if (l.startsWith('#')) break;
    if (/^\s*\|.*\|\s*$/.test(l) && !/^\s*\|[\s:|-]+\|\s*$/.test(l)) rows.push(l);
  }
  return Math.max(rows.length - 1, 0);
}

function deriveOpenUpdateState(paths, state, matData, evidence) {
  const openInfo = state.update.open;
  const rid = openInfo.id || path.basename(path.dirname(openInfo.record || ''));
  const recordRel = openInfo.record || `${paths.featureRel}/AR/story-src/updates/${rid}/record.json`;
  const recRead = readJsonSafe(path.resolve(paths.root, ...recordRel.split('/')));
  const rec = recRead.exists && !recRead.error ? recRead.data : null;
  const beforeRel = rec?.before?.path || `${paths.featureRel}/AR/story-src/updates/${rid}/before`;
  const notesRel = `${paths.featureRel}/AR/story-src/updates/${rid}/update-notes.md`;
  const notesAbs = path.join(paths.root, ...notesRel.split('/'));
  const notesText = fs.existsSync(notesAbs) ? fs.readFileSync(notesAbs, 'utf8') : '';
  const notesReady = Boolean(notesText.trim() && unchangedRows(notesText) >= 1);
  const unresolvedBases = (Array.isArray(rec?.comparison_bases) ? rec.comparison_bases : [])
    .filter(b => b?.status === 'unresolved')
    .map(b => b.system_item || b.path)
    .filter(Boolean);
  const round = {
    id: rec?.id || rid,
    status: rec?.status || (recRead.error ? 'unreadable' : 'missing'),
    record: recordRel,
    before: beforeRel,
    notes: notesText ? notesRel : null,
    requested_result: rec?.requested_result ?? null,
    unresolved_bases: unresolvedBases,
    pending: [],
  };
  if (rec?.status === 'restore_conflicted') {
    round.pending.push('存在撤回冲突（restore_conflicts），先核对开轮原貌并完成 update --action restore');
    return { stage: 'update', outcome: 'action', next: 'update --restore', update_round: round, evidence };
  }
  const pq = state?.pending_question;
  if (pq?.id && pq?.stage === 'update' && pq?.kind === 'base_confirmation' && (!pq.round_id || pq.round_id === rid)) {
    return {
      stage: 'update',
      outcome: 'wait',
      kind: 'human_question',
      question: pq.id,
      basis: pq.basis,
      ...(pq.question ? { prompt: pq.question } : {}),
      ...(Array.isArray(pq.candidates) ? { candidates: pq.candidates } : {}),
      ...(Array.isArray(pq.options) ? { options: pq.options } : {}),
      next: 'decide',
      update_round: round,
      evidence,
    };
  }
  if (!rec) {
    round.pending.push(`开轮记录 ${recordRel} 不可读（${recRead.error || '文件缺失'}）`);
    return { stage: 'update', outcome: 'action', next: 'update --status', update_round: round, evidence };
  }
  if (unresolvedBases.length) {
    round.pending.push(`comparison_bases 含 unresolved（${unresolvedBases.join('、')}），三方合并须先固定共同底稿或写明保全 L/H 原件`);
  }
  if (!notesReady) {
    round.pending.push(!notesText.trim() ? `缺少或为空：${notesRel}` : `${notesRel} 缺「不变项与理由」表格行`);
  }
  const docNeedsReg = rec.requested_result === 'documents'
    && (fs.existsSync(paths.storyPath) || state.story)
    && !inspectStoryQualificationReadOnly(paths, state).regCurrent;
  if (docNeedsReg) {
    round.pending.push('requested_result=documents 且当前 Story/蓝图尚待重审并运行 publish --register');
  }
  const blockingNotesOrDoc = !notesReady || docNeedsReg;
  return {
    stage: 'update',
    outcome: 'action',
    next: blockingNotesOrDoc ? 'update --status' : 'update --close',
    update_round: round,
    evidence,
  };
}

function nextPendingPhaseForCu(projectRoot, cuFid, fRes, preferredPhases = null) {
  const chain = Array.isArray(fRes?.phase_chain) ? fRes.phase_chain : [];
  if (!chain.length) return null;
  const reusedPhases = (Array.isArray(fRes?.reused_phases) ? fRes.reused_phases : [])
    .map(r => (typeof r === 'string' ? r : r?.phase))
    .filter(Boolean);
  const fullChain = [...new Set([...reusedPhases, ...chain])];
  const disp = currentDisposition(projectRoot, cuFid, fullChain);
  const ev = phaseEvidence(projectRoot, cuFid, chain);
  const blocking = disp?.status === 'ok' ? (disp.completion_blocking ?? []) : [];
  for (const ph of chain) {
    const blk = blocking.find(b => b.phase === ph);
    if (blk) return { phase: ph, disposition: disp, blockingItem: blk, evidence: ev };
  }
  if (ev?.status === 'ok' && ev.results) {
    for (const ph of chain) {
      const r = Array.isArray(ev.results) ? ev.results.find(x => x?.phase === ph) : ev.results?.[ph];
      if (!r || r.verdict !== 'fresh') return { phase: ph, disposition: disp, blockingItem: blocking[0] ?? null, evidence: ev };
    }
  }
  const preferred = (Array.isArray(preferredPhases) ? preferredPhases : []).find(p => chain.includes(p)) ?? chain[0];
  return { phase: preferred, disposition: disp, blockingItem: blocking[0] ?? null, evidence: ev };
}

function frozenActionCommand(cuFid, fRes, pending, projectRoot = '.', adapterOverride = null) {
  const ph = pending?.phase || fRes?.phase_chain?.[0] || 'plan';
  const st = phaseActionState(projectRoot, cuFid, ph);
  if (fRes?.scope_owner === 'run' && fRes?.run_id) {
    const adapter = adapterOverride || st.adapter || '<adapter>';
    return `npx ts-node framework/harness/scripts/goal-mode-entry.ts --feature ${cuFid} --run-id ${fRes.run_id} --adapter ${adapter} --run-mode attended --next`;
  }
  if (st.summary_verdict === 'PASS' && st.verifier_ok && st.verifier_verdict === 'PASS') {
    return `npx ts-node framework/harness/harness-runner.ts --sync-closure --phase ${ph} --feature ${cuFid}`;
  }
  if (st.summary_verdict === 'PASS' && st.has_verifier_request) {
    const adp = adapterOverride || st.adapter;
    return `npx ts-node framework/harness/harness-runner.ts --execute-verifier --phase ${ph} --feature ${cuFid}${adp ? ` --adapter ${adp}` : ''}`;
  }
  return `npx ts-node framework/harness/harness-runner.ts --phase ${ph} --feature ${cuFid}`;
}

function formatBlockedReasonForCu(u, prog, cuFid) {
  const blkEntry = Array.isArray(prog?.blocked)
    ? prog.blocked.find(b => b?.feature_id === cuFid || b?.change_unit_id === u?.change_unit_id)
    : null;
  if (blkEntry?.reasons?.length) return blkEntry.reasons.join('；');
  const rawReqs = Array.isArray(u?.requires) ? u.requires : (Array.isArray(u?.preconditions) ? u.preconditions : []);
  const reqIds = rawReqs.map(r => (typeof r === 'string' ? r : (r?.from_change_unit_id || r?.change_unit_id || r?.id || r?.feature_id))).filter(Boolean);
  if (reqIds.length && prog?.completion_by_id) {
    const unmet = reqIds.filter(rid => prog.completion_by_id[rid]?.state !== 'VALID');
    if (unmet.length) return `依赖前置 CU 未完成：${unmet.join('、')}`;
  }
  return (prog?.decision?.reasons ?? []).join('；') || `CU ${cuFid} 尚未满足就绪前提`;
}

/**
 * 单一 CU 动作选择器（只读）：供 `status`、`next` 与 `dispatch` 共用，按真实原生状态与候选终点决定下一步。
 */
export function selectCuAction(projectRoot, cuFid, opts = {}) {
  const root = path.resolve(projectRoot);
  const paths = opts.paths || resolveProjectPaths(root, opts.storyFeature || cuFid);
  const cuPaths = resolveProjectPaths(root, cuFid);
  const u = opts.unit ?? { feature_id: cuFid };
  const comp = opts.comp ?? null;
  const activeRunId = opts.activeRunId ?? null;
  const isReady = opts.isReady !== false;

  const rawCand = inspectScopeCandidate(root, cuFid);
  const cand = (rawCand.exists && opts.candCheckOpts)
    ? inspectScopeCandidate(root, cuFid, opts.candCheckOpts)
    : rawCand;
  const probePhase = opts.explicitPhase
    || (cand.exists ? (cand.phase_chain?.[0] || cand.completion_phases?.[0]) : null)
    || opts.requestedPhases?.[0]
    || 'plan';
  const fRes = readFeature(root, cuFid, probePhase);
  let cuEntry = { unit: u, resolved: fRes, completion: comp, candidate: cand, state: 'pending', phase: probePhase };

  if (!fRes || fRes.status === 'invalid' || fRes.status === 'stale') {
    const msg = (fRes?.issues ?? []).map(i => i?.message).filter(Boolean).join('；') || fRes?.error || fRes?.status || 'readFeature 失败';
    return { ...cuEntry, state: 'blocked', outcome: 'blocked', next: 'fix', reason: `CU ${cuFid} 原生读取失败（${fRes?.status ?? 'invalid'}：${msg}）` };
  }

  if (fRes.scope === 'frozen') {
    const chain = Array.isArray(fRes.phase_chain) ? fRes.phase_chain : [];
    if (!chain.length) {
      const reused = verifyReusedScope(root, cuFid, { goalRunId: fRes.run_id ?? undefined });
      const disp = currentDisposition(root, cuFid, reused?.phases ?? []);
      const deliv = verifyCuDeliverables(root, cuFid, { fRes, comp, disp, reused });
      const dispAllowed = Boolean(disp?.status === 'ok' && disp.completion_eligible && !(disp.completion_blocking?.length));
      if (reused.complete && !deliv.gaps.length && (comp?.state === 'VALID' || dispAllowed)) {
        return { ...cuEntry, state: 'satisfied', reused, disposition: disp, openable_artifacts: deliv.verified };
      }
      const reasons = [
        ...(reused.complete ? [] : (reused.reasons ?? ['缺可用工程结果或请求产物'])),
        ...deliv.gaps,
      ];
      return {
        ...cuEntry,
        state: 'blocked', outcome: 'blocked', next: 'fix', reused, disposition: disp,
        ...(deliv.verified.length ? { openable_artifacts: deliv.verified } : {}),
        ...(deliv.gaps.length ? { deliverable_gaps: deliv.gaps } : {}),
        reason: `CU ${cuFid} 作用域为空链但交付未通过原生闭环核验：${reasons.join('；') || '缺可用工程结果或请求产物'}`,
      };
    }

    const pendingOrder = opts.explicitPhase ? [opts.explicitPhase] : chain;
    const pending = nextPendingPhaseForCu(root, cuFid, fRes, pendingOrder);
    const disp = pending?.disposition;
    const ev = pending?.evidence;
    const chainFresh = Boolean(ev?.status === 'ok' && Array.isArray(ev.results)
      && chain.every(ph => {
        const r = ev.results.find(x => x?.phase === ph);
        return r && r.verdict === 'fresh';
      }));
    const dispOk = Boolean(disp?.status === 'ok' && disp.completion_eligible && !(disp.completion_blocking?.length) && chainFresh);
    const targetPhase = pending?.phase || chain[0];
    const targetRes = targetPhase === probePhase ? fRes : readFeature(root, cuFid, targetPhase);

    if (dispOk || comp?.state === 'VALID') {
      const deliv = verifyCuDeliverables(root, cuFid, { fRes, comp, disp, reused: null });
      if (!deliv.gaps.length) {
        return { ...cuEntry, state: 'satisfied', disposition: disp, openable_artifacts: deliv.verified };
      }
      if (comp?.state === 'VALID' || !pending?.blockingItem) {
        return {
          ...cuEntry,
          resolved: targetRes, phase: targetPhase, disposition: disp,
          state: 'blocked', outcome: 'blocked', next: 'fix',
          ...(deliv.verified.length ? { openable_artifacts: deliv.verified } : {}),
          deliverable_gaps: deliv.gaps,
          reason: `CU ${cuFid} 交付物核验未闭合：${deliv.gaps.join('；')}`,
        };
      }
    }

    if (fRes.scope_owner === 'run' || activeRunId) {
      const rid = fRes.run_id || activeRunId;
      const st = phaseActionState(root, cuFid, targetPhase);
      const adapter = opts.adapter || st.adapter || '<adapter>';
      return {
        ...cuEntry,
        resolved: targetRes, phase: targetPhase, disposition: disp,
        state: 'action', outcome: 'action', next: 'goal-mode-entry --next',
        scope_owner: 'run', run_id: rid,
        next_public_command: `npx ts-node framework/harness/scripts/goal-mode-entry.ts --feature ${cuFid} --run-id ${rid} --adapter ${adapter} --run-mode attended --next`,
        status_command: `npx ts-node framework/harness/scripts/goal-status.ts --feature ${cuFid} --run-id ${rid}`,
      };
    }
    return {
      ...cuEntry,
      resolved: targetRes, phase: targetPhase, disposition: disp,
      state: 'action', outcome: 'action', next: 'harness-runner',
      scope_owner: fRes.scope_owner ?? 'feature',
      next_public_command: frozenActionCommand(cuFid, targetRes ?? fRes, pending, root, opts.adapter),
      reason: pending?.blockingItem?.detail || `CU ${cuFid} 已冻结（owner=${fRes.scope_owner ?? 'feature'}），待推进 ${targetPhase}`,
    };
  }

  if (comp?.state === 'VALID') {
    const reused = verifyReusedScope(root, cuFid, { goalRunId: fRes.run_id ?? undefined });
    const disp = currentDisposition(root, cuFid, reused?.phases ?? []);
    const deliv = verifyCuDeliverables(root, cuFid, { fRes, comp, disp, reused });
    if (!deliv.gaps.length) {
      return { ...cuEntry, state: 'satisfied', reused, disposition: disp, openable_artifacts: deliv.verified };
    }
    return {
      ...cuEntry,
      state: 'blocked', outcome: 'blocked', next: 'fix', reused, disposition: disp,
      ...(deliv.verified.length ? { openable_artifacts: deliv.verified } : {}),
      deliverable_gaps: deliv.gaps,
      reason: `CU ${cuFid} completion=VALID 但交付物核验未闭合：${deliv.gaps.join('；')}`,
    };
  }

  if (activeRunId) {
    const st = phaseActionState(root, cuFid, probePhase);
    const adapter = opts.adapter || st.adapter || '<adapter>';
    return {
      ...cuEntry,
      state: 'action', outcome: 'action', next: 'goal-mode-entry --next',
      scope_owner: 'run', run_id: activeRunId,
      next_public_command: `npx ts-node framework/harness/scripts/goal-mode-entry.ts --feature ${cuFid} --run-id ${activeRunId} --adapter ${adapter} --run-mode attended --next`,
      status_command: `npx ts-node framework/harness/scripts/goal-status.ts --feature ${cuFid} --run-id ${activeRunId}`,
    };
  }

  if (cand.exists) {
    if (cand.matches_authorization && !(cand.unresolved?.length)) {
      if (cand.completion_target === 'feature') {
        const st = phaseActionState(root, cuFid, probePhase);
        const adapter = opts.adapter || st.adapter || '<adapter>';
        const reqPath = String(cand.requirement_path || opts.requirementFile || `${cuPaths.featureRel}/context/cu-requirement.md`).replace(/\\/g, '/');
        return {
          ...cuEntry,
          candidate: cand,
          state: 'action', outcome: 'action', next: 'prepare-run',
          scope_owner: 'run', completion_target: 'feature',
          next_public_command: `npx ts-node framework/harness/scripts/goal-mode-entry.ts --prepare-run --run-mode attended --feature ${cuFid} --adapter ${adapter} --requirement-file ${reqPath}`,
          reason: `CU ${cuFid} 候选作用域已在 feature.yaml 准备就绪（completion_target=feature），待执行 --prepare-run 创建 run 并由 run 出生冻结`,
        };
      }
      if (cand.completion_target === 'request') {
        return {
          ...cuEntry,
          candidate: cand,
          state: 'action', outcome: 'action', next: 'freeze-scope',
          scope_owner: 'feature', completion_target: 'request',
          next_public_command: `node ${paths.extensionDir}/devops/base/hooks/shared/knowledge-task.mjs --project-root . --feature ${cuFid} --freeze-scope`,
          reason: `CU ${cuFid} 独立 Feature 候选作用域已在 feature.yaml 准备就绪（completion_target=request），待执行只读冻结（--freeze-scope）`,
        };
      }
      return {
        ...cuEntry,
        candidate: cand,
        state: 'blocked', outcome: 'blocked', next: 'fix',
        reason: `CU ${cuFid} 候选作用域 completion_target 非法：${cand.completion_target ?? '缺失'}`,
      };
    }
    return {
      ...cuEntry,
      candidate: cand,
      state: 'blocked', outcome: 'blocked', next: 'fix',
      reason: cand.mismatch_reasons?.join('；') || cand.unresolved?.join('；') || `CU ${cuFid} 候选作用域未通过当前授权核验`,
    };
  }

  if (!isReady) {
    return {
      ...cuEntry,
      state: 'blocked', outcome: 'blocked', next: 'fix',
      reason: formatBlockedReasonForCu(u, opts.prog, cuFid),
    };
  }

  if (opts.forDispatch) {
    const plan = opts.scopePlan;
    if (!plan || (plan.missing?.length)) {
      return {
        ...cuEntry,
        state: 'blocked', outcome: 'blocked', next: 'fix',
        missing: plan?.missing ?? ['缺少可推导的阶段与结果依据'],
        reason: (plan?.missing ?? ['缺少可推导的阶段与结果依据']).join('；'),
      };
    }
    const quotedResults = plan.results
      .map(r => `--requested-results "${String(r).replace(/"/g, '\\"')}"`)
      .join(' ');
    const reqBasis = String(plan.reqBasisFile || opts.requirementFile || `${cuPaths.featureRel}/context/cu-requirement.md`).replace(/\\/g, '/');
    return {
      ...cuEntry,
      phase: plan.phases[0] || probePhase,
      state: 'action', outcome: 'action', next: 'prepare-scope',
      completion_target: plan.compTarget,
      derived_phases: plan.phases,
      derived_results: plan.results,
      next_public_command: `npx ts-node framework/harness/scripts/goal-mode-entry.ts --prepare-scope --completion-target ${plan.compTarget} --requested-phases ${plan.phases.join(',')} ${quotedResults} --feature ${cuFid} --requirement-file ${reqBasis}`,
    };
  }

  return {
    ...cuEntry,
    state: 'action', outcome: 'action', next: 'dispatch',
    next_public_command: `${paths.cliCommand} dispatch --feature ${cuFid}${opts.storyFeature ? ` --story-feature ${opts.storyFeature}` : ''}`,
  };
}

function inspectS6Delivery(paths, state, curStorySha = null) {
  void curStorySha;
  const evidence = [
    ['AR/story-src/state.json', paths.statePath],
    ['AR/story.md', paths.storyPath],
    ['AR/story-src/publish.json', paths.publishPath],
  ].filter(([, abs]) => fs.existsSync(abs)).map(([rel]) => rel);
  let pubState = null;
  try {
    if (state?.story || fs.existsSync(paths.publishPath) || state?.publish_state) {
      pubState = derivePublishState(paths, state);
    }
  } catch (e) {
    pubState = { status: 'error', error: e.message, receipt: `${paths.featureRel}/AR/story-src/publish.json` };
  }
  const bpId = state?.blueprint?.blueprint_id || paths.feature;
  const prog = cuProgression(paths.root, bpId);
  if (prog.status !== 'ok') {
    return {
      stage: 'S6', outcome: 'blocked', next: 'fix',
      owner: prog.owner || 'design',
      reason: `蓝图 ${bpId} 读取或 CU 准备校验失败（${prog.status}：${prog.error}）`,
      ...(pubState ? { publish_state: pubState } : {}),
      progression: prog, evidence,
    };
  }
  if (prog.corrupt_runs?.length) {
    return {
      stage: 'S6', outcome: 'blocked', next: 'fix',
      owner: 'host', reason: prog.decision?.reasons?.join('；') || '存在损坏的 goal-run 目录',
      ...(pubState ? { publish_state: pubState } : {}),
      progression: prog, evidence,
    };
  }
  if (!prog.units.length || prog.decision?.action === 'design_preparation_required') {
    return {
      stage: 'S6', outcome: 'action', next: 'check:change-unit',
      owner: 'design',
      reason: (prog.decision?.reasons ?? prog.prep_entry?.reasons ?? []).join('；') || '当前蓝图尚无已接受活动 CU，先查 check-change-unit --readiness',
      next_public_command: `npx ts-node framework/harness/scripts/check-change-unit.ts --project-root . --blueprint ${bpId} --readiness --json`,
      ...(pubState ? { publish_state: pubState } : {}),
      progression: prog, evidence,
    };
  }
  const activeRunIdByCu = new Map((prog.active_runs ?? []).map(r => [r.featureId, r.runId]));
  const orderedUnits = [...prog.units];
  const readyIds = new Set((prog.ready ?? []).map(u => u.feature_id));
  orderedUnits.sort((a, b) => {
    const aAct = activeRunIdByCu.has(a.feature_id) ? 0 : (readyIds.has(a.feature_id) ? 1 : 2);
    const bAct = activeRunIdByCu.has(b.feature_id) ? 0 : (readyIds.has(b.feature_id) ? 1 : 2);
    if (aAct !== bAct) return aAct - bAct;
    return Number(a.priority ?? 0) - Number(b.priority ?? 0);
  });

  const cuStates = [];
  for (const u of orderedUnits) {
    const cuFid = u.feature_id;
    const comp = prog.completion_by_id?.[u.change_unit_id] ?? null;
    const cuEntry = selectCuAction(paths.root, cuFid, {
      unit: u,
      comp,
      isReady: readyIds.has(cuFid),
      activeRunId: activeRunIdByCu.get(cuFid) ?? null,
      prog,
      storyFeature: paths.feature,
      paths,
      forDispatch: false,
    });
    cuStates.push(cuEntry);
  }

  // 先求各 CU 可行动作，再在可推进项中按排序选择；A 受阻且 B 独立就绪时选 B，同时保留 A 的受阻原因
  const chosen = cuStates.find(c => c.state === 'action')
    ?? cuStates.find(c => c.state === 'blocked')
    ?? null;
  const blockedCus = cuStates
    .filter(c => c.state === 'blocked')
    .map(c => ({ feature_id: c.unit.feature_id, reason: c.reason }));

  if (!chosen) {
    const artifacts = [...new Set(cuStates.flatMap(c => c.openable_artifacts ?? []))];
    return {
      stage: 'S6', outcome: 'complete', next: 'done',
      reason: `全部 ${cuStates.length} 个活动 CU 已完成施工、验证与收尾`,
      ...(artifacts.length ? { openable_artifacts: artifacts } : {}),
      ...(pubState ? { publish_state: pubState } : {}),
      cu_states: cuStates, progression: prog, evidence,
    };
  }
  return {
    stage: 'S6', outcome: chosen.outcome, next: chosen.next,
    current_cu: chosen.unit.feature_id, current_phase: chosen.phase,
    scope_owner: chosen.scope_owner ?? chosen.resolved?.scope_owner ?? null,
    current_run_id: chosen.run_id ?? chosen.resolved?.run_id ?? null,
    next_public_command: chosen.next_public_command ?? null,
    ...(chosen.status_command ? { status_command: chosen.status_command } : {}),
    ...(chosen.reason ? { reason: chosen.reason } : {}),
    ...(blockedCus.length ? { blocked_cus: blockedCus } : {}),
    ...(pubState ? { publish_state: pubState } : {}),
    current_cu_state: chosen, cu_states: cuStates, progression: prog, evidence,
  };
}

function deriveStageState(paths, state, opts = {}) {
  const evidence = [
    ['AR/story-src/state.json', paths.statePath], ['AR/story-src/fetched.json', paths.fetchedPath],
    ['AR/story-src/materials.json', paths.materialsPath], ['blueprint/requirement-source-materialization.json', paths.materializationPath],
    ['blueprint/component-blueprint.yaml', paths.blueprintPath], ['blueprint/component-blueprint.review.md', paths.reviewProjectionPath],
    ['AR/story.md', paths.storyPath], ['AR/story-src/publish.json', paths.publishPath],
  ].filter(([, abs]) => fs.existsSync(abs)).map(([rel]) => rel);
  const fetched = readJsonSafe(paths.fetchedPath), mat = readJsonSafe(paths.materialsPath);
  if (mat.error) return { stage: 'S2', outcome: 'blocked', next: 'import', evidence, reason: `materials.json 解析失败：${mat.error}` };
  if (mat.exists && mat.data && mat.data.schema !== 1) return { stage: 'S2', outcome: 'blocked', next: 'import', evidence, reason: 'AR/story-src/materials.json 为旧版格式，本版不再支持；请在旧版收口或清理旧材料索引后重新 import' };
  if (state?.update?.open) return deriveOpenUpdateState(paths, state, mat.data, evidence);
  if (state?.update?.stage === 'inputs') {
    const pqU = state.pending_question;
    if (pqU?.id && pqU?.stage === 'update') {
      return {
        stage: 'update', outcome: 'wait', kind: 'human_question', question: pqU.id, basis: pqU.basis,
        ...(Array.isArray(pqU.options) ? { options: pqU.options } : {}), next: 'decide', evidence,
      };
    }
    if (state.update.pending_supplement) {
      return { stage: 'update', outcome: 'wait', next: 'import', evidence, reason: 'update 阶段等待补充材料放入 inbox/ 并执行 import（随后重跑 update --action inputs）' };
    }
    if (state.update.confirmed_basis && state.update.confirmed_basis === state.update.inputs_basis) {
      return { stage: 'update', outcome: 'action', next: 'update --prepare', evidence };
    }
    return { stage: 'update', outcome: 'action', next: 'update --inputs', evidence };
  }
  if (!state) return { stage: 'S1', outcome: 'action', next: 'next', evidence };
  const gs = materialGateState(paths, state, mat.data);
  if (!gs.hasMat) return { stage: 'S1', outcome: 'action', next: (paths.source === 'system' && !fetched.exists) ? 'fetch' : 'import', evidence };
  const pq = state.pending_question;
  if (pq?.id && pq?.basis && pq.stage !== 'S5' && !(pq.id.startsWith('materials') && gs.basis && pq.basis !== gs.basis)) {
    return {
      stage: pq.stage || 'S2', outcome: 'wait', kind: 'human_question', question: pq.id, basis: pq.basis,
      ...(pq.question ? { prompt: pq.question } : {}),
      ...(Array.isArray(pq.conflicts) ? { conflicts: pq.conflicts } : {}),
      ...(Array.isArray(pq.options) ? { options: pq.options } : {}), next: 'decide', evidence,
    };
  }
  if (gs.pendingSupplement) {
    return { stage: 'S2', outcome: 'wait', next: 'import', evidence, reason: '等待补充材料放入 inbox/ 并执行 import（材料变化后将重新提问确认）' };
  }
  if (!gs.confirmed) return { stage: 'S2', outcome: 'action', next: 'decide', evidence };
  if (gs.hasSystem && !fs.existsSync(paths.materializationPath)) return { stage: 'S2', outcome: 'action', next: 'import --scope', evidence };
  const bpSha = fs.existsSync(paths.blueprintPath) ? `sha256:${sha256Hex(fs.readFileSync(paths.blueprintPath))}` : null;
  const projSha = fs.existsSync(paths.reviewProjectionPath) ? sha256Hex(fs.readFileSync(paths.reviewProjectionPath)) : null;
  const admission = isAdmittedBlueprintCurrentOrEquivalent(paths, state, bpSha, projSha);
  if (opts?._bpCache) {
    opts._bpCache.designRead = admission.designRead ?? null;
    opts._bpCache.bpDoc = admission.parsedBp ?? null;
  }
  if (!admission.admitted) {
    const q = admission.latestBpQ;
    if (admission.pending_questioning) {
      return {
        stage: 'S3', outcome: 'action', next: 'review --receive', evidence,
        ...(q ? {
          q_task: q.task, q_report: q.report, q_provider: q.provider_label ?? null, q_round: q.round_id,
          q_report_present: Boolean(admission.qState?.report_present),
        } : {}),
        ...(admission.reason ? { reason: admission.reason } : {}),
      };
    }
    if (admission.questioning_blocked) {
      return {
        stage: 'S3', outcome: 'action', next: 'review --prepare', evidence,
        questioning_blocked: true,
        ...(q ? { failed_report: q.report, q_merged: q.received?.merged_path ?? null, q_round: q.round_id } : {}),
        ...(admission.reason ? { reason: admission.reason } : {}),
      };
    }
    if (admission.projection_status && admission.projection_status !== 'current') {
      return { stage: 'S3', outcome: 'action', next: 'review --admit', evidence, ...(q ? { q_round: q.round_id } : {}), reason: admission.reason, ...(admission.rebuild_command ? { rebuild_command: admission.rebuild_command } : {}) };
    }
    if (admission.pending_admit) {
      return { stage: 'S3', outcome: 'action', next: 'review --admit', evidence, ...(q ? { q_round: q.round_id, q_task: q.task, q_report: q.report } : {}), ...(admission.reason ? { reason: admission.reason } : {}), ...(admission.rebuild_command ? { rebuild_command: admission.rebuild_command } : {}) };
    }
    return { stage: 'S3', outcome: 'action', next: fs.existsSync(paths.blueprintPath) ? 'review --prepare' : 'next', evidence, ...(q ? { q_round: q.round_id } : {}), ...(admission.reason ? { reason: admission.reason } : {}), ...(admission.rebuild_command ? { rebuild_command: admission.rebuild_command } : {}) };
  }
  const { curStorySha, identity, rev, regCurrent } = inspectStoryQualificationReadOnly(paths, state, { bpSha, projSha, bpDoc: admission.parsedBp, admission });
  if (!regCurrent) {
    if (!fs.existsSync(paths.storyPath)) return { stage: 'S4', outcome: 'action', next: 'project', evidence };
    const storyComplete = typeof opts?.isStoryComplete === 'function'
      ? opts.isStoryComplete(paths)
      : !/<!--\s*待写/.test(fs.readFileSync(paths.storyPath, 'utf8'));
    if (!storyComplete) return { stage: 'S4', outcome: 'action', next: 'check', evidence };
    if (rev?.pending_story_review) {
      const pendingSr = rev.pending_story_review;
      return {
        stage: 'S4',
        outcome: 'action',
        next: 'review --receive',
        review_task: pendingSr.task,
        next_public_command: storyReceiveCommand(paths, pendingSr.task, pendingSr.report),
        evidence,
        reason: `存在待收件的最新 Story 独立审查任务 ${pendingSr.task}，须先执行 review --receive，不得沿用旧通过结论`,
      };
    }
    if (rev?.failed_story_review) {
      const failSr = rev.failed_story_review;
      return {
        stage: 'S4',
        outcome: 'action',
        next: 'check',
        edit_target: 'AR/story.md',
        evidence,
        failed_report: failSr.report,
        reason: `当前版 Story 独立审查未通过（r${failSr.round_id}，blocker=${failSr.blocker_count}，报告 ${failSr.report}）；请按报告修订 AR/story.md（若属蓝图设计事实错误，按 story-write.md 交回设计负责方）后执行 project 与 check（若确需不改稿重审同版，请显式执行 review --prepare --new）`,
      };
    }
    if (rev?.pending_figures?.length) {
      const needFig = rev.pending_figures[0];
      const pendingFig = rev.pending_figure_reviews?.[needFig];
      if (pendingFig) {
        return {
          stage: 'S4',
          outcome: 'action',
          next: 'review --receive',
          figure_id: needFig,
          review_task: pendingFig.task,
          next_public_command: storyReceiveCommand(paths, pendingFig.task, pendingFig.report),
          evidence,
          reason: `单图 ${needFig} 存在待收件独立复核任务 ${pendingFig.task}，须先执行 review --receive`,
        };
      }
      const failFig = rev.failed_figure_reviews?.[needFig];
      if (failFig) {
        const figCheck = identity?.figureAssets?.[needFig]?.check;
        const svgDiags = figCheck && !figCheck.ok ? (figCheck.issues ?? []) : [];
        return {
          stage: 'S4',
          outcome: 'action',
          next: 'next',
          edit_target: `AR/figures/${needFig}.svg`,
          figure_id: needFig,
          evidence,
          failed_report: failFig.report,
          ...(svgDiags.length ? { svg_diagnostics: svgDiags } : {}),
          reason: `单图 ${needFig} 独立复核未通过（r${failFig.round_id}，blocker=${failFig.blocker_count}，报告 ${failFig.report}）；请先修订 AR/figures/${needFig}.svg（若图义有误回 AR/story.md 改 Mermaid 并 project）${svgDiags.length ? `，并先修复 SVG 结构检查问题：${svgDiags.join('；')}` : ''}；改好后运行 next 推进重派（若确需原图重审，请显式加 --new）`,
        };
      }
      return {
        stage: 'S4',
        outcome: 'action',
        next: identity?.figureAssets?.[needFig]?.present ? `review --prepare --figure ${needFig}` : `make-svg --figure ${needFig}`,
        evidence,
      };
    }
    return { stage: 'S4', outcome: 'action', next: rev?.deliverable ? 'publish --register' : 'review --prepare', evidence };
  }
  if (pq?.id && pq?.basis && pq.stage === 'S5') {
    return {
      stage: 'S5', outcome: 'wait', kind: 'human_question', question: pq.id, basis: pq.basis,
      ...(pq.question ? { prompt: pq.question } : {}),
      ...(Array.isArray(pq.conflicts) ? { conflicts: pq.conflicts } : {}),
      ...(Array.isArray(pq.options) ? { options: pq.options } : {}), next: 'decide', evidence,
    };
  }
  return inspectS6Delivery(paths, state, curStorySha, opts?._bpCache ?? null);
}

function evaluateStatus(paths, state, opts = {}) {
  const d = deriveStageState(paths, state, opts);
  if (opts?._bpCache && Array.isArray(d.cu_states)) opts._bpCache.cuStates = d.cu_states;
  const workRemaining = d.outcome === 'complete'
    ? false
    : (d.outcome === 'action' || d.outcome === 'wait' || d.outcome === 'blocked')
      ? true
      : null;
  let livePubState = d.publish_state ?? null;
  if (!livePubState && state && (state.story || fs.existsSync(paths.publishPath) || state.publish_state)) {
    try {
      livePubState = derivePublishState(paths, state);
    } catch (e) {
      livePubState = { status: 'error', error: e.message, receipt: `${paths.featureRel}/AR/story-src/publish.json` };
    }
  }
  const summary = {
    ok: true, feature: paths.feature, source: paths.source, stage: d.stage, outcome: d.outcome, work_remaining: workRemaining, next: d.next, evidence: d.evidence,
    ...(d.kind === 'human_question' ? {
      kind: 'human_question', question: d.question, basis: d.basis,
      ...(d.prompt ? { prompt: d.prompt } : {}),
      ...(d.conflicts ? { conflicts: d.conflicts } : {}),
      ...(d.candidates ? { candidates: d.candidates } : {}),
      ...(d.options ? { options: d.options } : {}),
    } : {}),
    ...(d.update_round ? { update_round: d.update_round } : {}),
    ...(d.reason ? { reason: d.reason } : {}),
    ...(d.failed_report ? { failed_report: d.failed_report } : {}),
    ...(d.edit_target ? { edit_target: d.edit_target } : {}),
    ...(d.review_task ? { review_task: d.review_task } : {}),
    ...(d.figure_id ? { figure_id: d.figure_id } : {}),
    ...(d.svg_diagnostics ? { svg_diagnostics: d.svg_diagnostics } : {}),
    ...(d.q_task ? { q_task: d.q_task, q_report: d.q_report, q_provider: d.q_provider } : {}),
    ...(d.q_round !== undefined ? { q_round: d.q_round } : {}),
    ...(d.q_report_present !== undefined ? { q_report_present: d.q_report_present } : {}),
    ...(d.questioning_blocked ? { questioning_blocked: true } : {}),
    ...(d.q_merged ? { q_merged: d.q_merged } : {}),
    ...(d.rebuild_command ? { rebuild_command: d.rebuild_command } : {}),
    ...(d.current_cu ? { current_cu: d.current_cu } : {}),
    ...(d.current_phase ? { current_phase: d.current_phase } : {}),
    ...(d.scope_owner ? { scope_owner: d.scope_owner } : {}),
    ...(d.current_run_id ? { current_run_id: d.current_run_id } : {}),
    ...(d.next_public_command ? { next_public_command: d.next_public_command } : {}),
    ...(d.openable_artifacts ? { openable_artifacts: d.openable_artifacts } : {}),
    ...(d.blocked_cus ? { blocked_cus: d.blocked_cus } : {}),
    ...(livePubState ? { publish_state: livePubState } : {}),
  };
  return { derived: d, summary };
}

export function readStatus(projectRoot, feature, opts = {}) {
  const paths = resolveProjectPaths(projectRoot, feature);
  const loaded = loadStateForFeature(paths);
  if (!loaded.ok) return loaded;
  return evaluateStatus(paths, loaded.state, opts).summary;
}

const renderCard = (goal, inputs, outputs, exempt, cmd) =>
  ['当前阶段与唯一目标', goal, '', '必读输入', ...inputs, '', '产出与硬条件', ...outputs, '', '合法豁免', exempt, '', '完成后的命令', cmd].join('\n') + '\n';

function buildTaskCard(paths, s, bpCache = null) {
  const cli = paths.cliCommand, id = paths.feature;
  if (s.stage === 'S1' && s.next === 'fetch') {
    return renderCard(`S1，为系统单 ${id} 拉取上游材料并导入工作区。`, [`${paths.extensionDir}/devops/base/skills/story/SKILL.md §需求系统 Token`],
      [`运行 \`node ${paths.extensionDir}/devops/adapters/scripts/story.js fetch ${id} <token> --project-root . --out ${paths.featureRel}/inbox/fetch-<时刻>\`。`, `已备好 ${paths.featureRel}/inbox/ 后导入材料索引。`],
      '系统单缺件按 absent 记录，可由用户补充到 inbox/ 后一并导入。', `${cli} import --feature ${id}`);
  }
  if (s.stage === 'S1') {
    return renderCard(`S1，将 ${id} 收件箱中的材料导入索引并生成可读稿。`, [`${paths.featureRel}/inbox/ 中的原件与可选 .classify.json`, `${paths.extensionDir}/devops/base/skills/story/rules/inbox_import.md`],
      [`写入 ${paths.materialsRel}（保留原件与版本摘要，区分同名异目录）。`], '本地需求不请求需求系统或 Token。', `${cli} import --feature ${id}`);
  }
  if (s.stage === 'S2' && s.outcome === 'wait' && s.next === 'import') {
    return renderCard(`S2，等待为 ${id} 补充材料后重新导入。`, [`${paths.materialsRel}（当前选择：需补充材料，材料未变化前不重放推进）`],
      [`把新增或修订材料放入 ${paths.featureRel}/inbox/ 并写好 .classify.json 后导入；仅当内容变化时将发出新一轮材料确认问题。`],
      '暂无新增或取消补件时，须先在收件箱补齐并导入后再重新确认范围。', `${cli} import --feature ${id}`);
  }
  if (s.stage === 'S2' && s.outcome === 'wait') {
    return renderCard(`S2，等待用户对 ${id} 当前材料范围给出真实答复。`, [`${paths.materialsRel} 与本轮提问（question=${s.question}，basis=${s.basis}）`],
      ['把四字段 JSON（`{"id":"<question>","basis":"<basis>","choice":"<选项key>","reply":"<用户逐字原话>"}`）写入 input JSON，禁止模型代答或推测。'], '需补充材料时先放进 inbox/ 并重跑 import，不强行确认。',
      `${cli} decide --feature ${id} --input ${paths.featureRel}/AR/story-src/answer-input.json`);
  }
  if (s.stage === 'S5' && s.outcome === 'wait') {
    const isRestore = s.question === 'restore-overwrite';
    const guidance = isRestore
      ? '核指定正文前像、最近实际改变正文的操作和远端现状。恢复后只签被恢复的正文，未动的附件沿各自当前回执。'
      : '按本单已获准的实际选件交付。逐件核当前原件和读回，报告已收、缺项及其影响。发生外改时仅询问该件当次覆盖。';
    const actionLabel = isRestore ? '远端恢复覆盖确认' : '远端归档覆盖确认';
    const nextFollow = isRestore ? 'publish --restore' : 'publish --archive';
    const itemList = (s.conflicts ?? []).map(c => c?.name).filter(Boolean).join('、') || '远端已有版本或审稿改动';
    const promptOne = String(s.prompt ?? '').replace(/\s+/g, ' ').trim();
    return renderCard(`S5，等待用户确认 ${id} 的${actionLabel}（${s.question}：overwrite / abort）。${guidance}`,
      [`${paths.stateRel} 待答问题（question=${s.question}，basis=${s.basis}，冲突项：${itemList}）`,
        ...(promptOne ? [`问题原文：${promptOne.slice(0, 240)}`] : [])],
      [`按用户真实答复将四字段 JSON（\`{"id":"${s.question}","basis":"${s.basis}","choice":"overwrite|abort","reply":"<用户逐字原话>"}\`）写入 input JSON 运行 decide；选 overwrite 后再跑 \`${nextFollow}\`。`],
      '禁止模型代答或未经确认覆盖远端已有方案/评审稿。',
      `${cli} decide --feature ${id} --input ${paths.featureRel}/AR/story-src/answer-input.json`);
  }
  if (s.stage === 'S2' && s.next === 'import --scope') {
    return renderCard(`S2，为系统单 ${id} 生成蓝图来源物化信封。`, [`${paths.materialsRel}（当前材料已确认）`, `${paths.extensionDir}/devops/base/skills/story/rules/inbox_import.md`],
      [`准备条目数组 JSON 并执行原生来源校验，写出 ${paths.featureRel}/blueprint/requirement-source-materialization.json。`],
      '按本轮采用的系统/补充来源定位需求条目。', `${cli} import --feature ${id} --scope ${paths.featureRel}/AR/story-src/scope-items.json --component <组件标识>`);
  }
  if (s.stage === 'S2') {
    return renderCard(`S2，完成 ${id} 读会/取材定界、材料确认与蓝图来源物化。`, [`${paths.materialsRel} 及阅读稿；有会议读 phases/meeting-read.md`, `${paths.extensionDir}/devops/base/skills/story/rules/inbox_import.md`],
      ['材料确认入 state.json，系统/蓝图条目按原生校验生成来源物化。'], '无会议材料跳过读会；已确认同基线材料直接复用。', `${cli} next --feature ${id}`);
  }
  if (s.stage === 'S3') {
    const cmdS3 = s.rebuild_command ? s.rebuild_command
      : s.next === 'review --receive'
        ? `${cli} review --feature ${id} --target blueprint --receive --task ${s.q_task || '<任务md路径>'} --provider ${s.q_provider || '<本轮独立提供者>'} --completion '<HOST_COMPLETION_JSON>' --receipt '<RAW_RECEIPT_JSON>'`
        : (['review --prepare', 'review --admit'].includes(s.next) ? `${cli} ${s.next} --feature ${id}` : `${cli} next --feature ${id}`);
    const s3Inputs = s.next === 'review --receive'
      ? [
        ...(s.q_task ? [`待收质询任务：${s.q_task}（报告：${s.q_report}，盘面报告：${s.q_report_present ? '已落盘待核' : '尚未写入'}，provider：${s.q_provider || '<本轮独立提供者>'}）`] : []),
        `${paths.extensionDir}/devops/base/hooks/blueprint/reviewer.md（独审四态与质询规程）`,
        `${paths.materialsRel} 采用版本与有效人答`,
      ]
      : s.next === 'review --admit'
        ? [
          ...(s.q_task ? [`已通过质询任务：${s.q_task}（报告：${s.q_report}）`] : []),
          `${paths.featureRel}/blueprint/component-blueprint.yaml（与 r${s.q_round ?? '?'} 已收候选一致）`,
        ]
        : s.questioning_blocked
          ? [
            ...(s.failed_report ? [`上轮质询报告：${s.failed_report}`] : []),
            ...(s.q_merged ? [`上轮累计质询结论：${s.q_merged}`] : []),
            `${paths.extensionDir}/devops/base/hooks/blueprint/author.md`,
            `${paths.extensionDir}/devops/base/hooks/blueprint/reviewer.md（独审四态与质询规程）`,
            `${paths.materialsRel} 采用版本与有效人答`,
          ]
          : [
            `原生 /component-design 入口（知识取材命令：\`node ${paths.extensionDir}/devops/base/hooks/shared/knowledge-task.mjs --project-root . --blueprint ${id} --action discovery --audience author\` 与 \`--action design --audience author\`）`,
            `${paths.extensionDir}/devops/base/hooks/blueprint/author.md`,
            `${paths.extensionDir}/devops/base/hooks/blueprint/reviewer.md（独审四态与质询规程）`,
            `${paths.materialsRel} 采用版本与有效人答`,
          ];
    const s3Outputs = s.next === 'review --receive'
      ? ['当前已有待收蓝图质询任务（禁止重复派发）；确认已派不再重派，确认未派才按原任务派一次，状态不明先核宿主本次调用；文件出现不等于已终止，无文件也不代表未派；收到真实终止与回执后执行下面的接收命令（含 blocker 也要先 `review --receive`，随后按结果修订或 `--admit`）；仅确已撤回且无合法可收报告（或前件已损坏）时才用 `review --target blueprint --prepare --new --task <p> --completion <j> --reason <说明>` 保留原件替代失效轮。']
      : s.next === 'review --admit'
        ? ['工作稿与已通过零阻断的质询候选一致，直接执行正式准入刷新正式蓝图与投影（不重派、不重收）。']
        : [`生成 ${paths.featureRel}/blueprint/component-blueprint.yaml（写操作四态：明确成功/明确拒绝/部分副作用/结果未知），经 review --prepare/--receive/--admit 独立质询并准入刷新投影（修订轮默认沿上次已收回复按受影响范围复派）。`];
    return renderCard(s.reason ? `S3，${s.reason}`
      : s.next === 'review --admit' ? `S3，本轮蓝图质询已通过且无阻断，执行正式准入并刷新投影。`
        : `S3，完成 ${id} 同根组件蓝图设计、独立质询与准入。`,
    s3Inputs,
    s3Outputs,
    '无外部/持久化写副作用的操作可不挂 operation_outcomes；外部未定记 open_decision；显式 `--full` 才强制全范围复核。',
    cmdS3);
  }
  if (s.stage === 'S4') {
    const bpCanonical = `${paths.featureRel}/blueprint/component-blueprint.yaml（未知/部分生效/恢复者四态章节直接核 canonical 字段）`;
    if (s.next.startsWith('make-svg --figure ')) {
      const fid = s.next.slice('make-svg --figure '.length).trim();
      return renderCard(
        `S4，正式图 ${fid} 尚缺增强 SVG，先按图源制作 ${fid}.svg（未制图前不得派单图复核）。`,
        [`${paths.extensionDir}/devops/base/skills/story/reference/svg.md`, `${paths.featureRel}/AR/story-src/figures/${fid}.mmd`, `${paths.featureRel}/AR/story.md`, bpCanonical, `${paths.featureRel}/blueprint/component-blueprint.review.md（同版蓝图）`],
        [`依据 ${fid}.mmd 与邻接正文制作 ${paths.featureRel}/AR/figures/${fid}.svg 并通过 \`docx-svg.py --check-svg\`；落盘后再派独立单图复核。`],
        '若发现图义有误或无需增强，回 AR/story.md 修订正式 Mermaid 并重新成文审查。',
        `${cli} review --prepare --figure ${fid} --creator <制作者或会话标识> --feature ${id}`,
      );
    }
    if (s.figure_id && s.edit_target === `AR/figures/${s.figure_id}.svg`) {
      const fid = s.figure_id;
      const svgDiags = Array.isArray(s.svg_diagnostics) ? s.svg_diagnostics : [];
      return renderCard(
        `S4，${s.reason || `单图 ${fid} 独立复核未通过，请先按复核报告修订 ${paths.featureRel}/AR/figures/${fid}.svg`}`,
        [s.failed_report || `${paths.featureRel}/AR/story-src/reviews/`, `${paths.featureRel}/AR/figures/${fid}.svg`, `${paths.featureRel}/AR/story-src/figures/${fid}.mmd`, `${paths.featureRel}/AR/story.md`, `${paths.extensionDir}/devops/base/skills/story/reference/svg.md`, bpCanonical],
        [
          ...(svgDiags.length ? [`当前 SVG 结构诊断未通过（请一并修复）：${svgDiags.join('；')}`] : []),
          `依据未通过复核报告修订 ${paths.featureRel}/AR/figures/${fid}.svg 并通过 \`docx-svg.py --check-svg\`；若图义有误回 ${paths.featureRel}/AR/story.md 改正式 Mermaid 并 \`project\`，改好后由 \`next\` 推进重派。`,
        ],
        `仅当未改图而确有理由复查同版资产时，显式运行 \`${cli} review --prepare --figure ${fid} --new --creator <制作者或会话标识> --feature ${id}\`。`,
        `${cli} next --feature ${id}`,
      );
    }
    const stForCard = readJsonSafe(paths.statePath).data;
    const summary = summarizeAuthoringInputs(paths, stForCard, bpCache?.bpDoc ?? null, bpCache?.designRead ?? null);
    if (s.edit_target === 'AR/story.md') {
      return renderCard(
        `S4，${s.reason || `${id} 当前版 Story 独立审查未通过，请先按报告修订正文`}`,
        [s.failed_report || `${paths.featureRel}/AR/story-src/reviews/`, `${paths.featureRel}/AR/story.md`, `${paths.extensionDir}/devops/base/skills/story/phases/story-write.md`, bpCanonical, `${paths.featureRel}/blueprint/component-blueprint.review.md（同版蓝图）`, ...summary.cardLines],
        [`逐条处理未通过报告的阻断与开放发现，修订 ${paths.featureRel}/AR/story.md 并通过 \`project\` 与 \`check\`（若发现蓝图设计事实有误，按 \`story-write.md\` 交回设计负责方）；改稿后 \`next\` 将清除旧阻断路由至 \`review --prepare\`。`],
        `仅当未改稿而确有理由重审同版正文时，显式运行 \`${cli} review --prepare --new --feature ${id}\`。`,
        `${cli} check --feature ${id}`,
      );
    }
    const nextCmd = s.next.startsWith('review --prepare --figure ')
      ? `${cli} ${s.next} --creator <制作者或会话标识> --feature ${id}`
      : s.next === 'review --receive'
        ? (s.next_public_command || (s.review_task
          ? storyReceiveCommand(paths, s.review_task, 'reply.md')
          : `${cli} review --receive --feature ${id} --task <实际待收task路径> --completion '{"invocation":"<调用标识>","state":"completed"}' --receipt '{"status":"ok","report_path":"reply.md","sha256":"<64位小写hex>","blocker_count":<整数>}' --executor <独立读者或会话标识>`))
        : `${cli} ${s.next} --feature ${id}`;
    const goal = s.next === 'project' ? `S4，在已准入蓝图上先生成 ${id} 十章骨架。`
      : s.next === 'check' ? `S4，直接在 ${paths.featureRel}/AR/story.md 完成全部十章并过正式 check。`
        : s.next === 'review --receive' && s.reason ? `S4，${s.reason}`
          : s.next.startsWith('review --prepare --figure ') ? `S4，${id} 的增强 SVG 已就绪，请传入真实制作者身份派发独立单图复核。`
            : `S4，完成 ${id} 独立审查与正式登记。`;
    return renderCard(goal,
      [`${paths.extensionDir}/devops/base/skills/story/phases/story-write.md`, `${paths.extensionDir}/devops/base/skills/story/contracts/story-chapters.json（十章读者问题与成文起点）`, bpCanonical, `${paths.featureRel}/blueprint/component-blueprint.review.md（同版蓝图）`, ...summary.cardLines],
      [`按十章合同与读者问题直接在 ${paths.featureRel}/AR/story.md` + ' 写全正文并过 `check`；从读者要做的动作写起，沿正式图走查确认难追且重排有益时制作同 ID 增强 SVG，事实写反回 `AR/story.md` 改正式 Mermaid；任务返回后，先用本任务、原始终止回执和报告接收结论，再按报告决定改哪里。否决也交回。完成独审与单图复核后 `publish --register`。'],
      '清楚简单的图直接保留 Mermaid，无需写豁免；无独立读者时可用 `review --prepare --reader unavailable --reason ...` 披露首稿。',
      nextCmd);
  }
  if (s.stage === 'S5' && s.outcome !== 'complete') {
    const nextCmd = s.next === 'decide' ? `${cli} decide --feature ${id} --input ${paths.featureRel}/AR/story-src/answer-input.json`
      : (paths.source === 'system' ? `${cli} publish --archive --feature ${id}` : `${cli} check --deliver --feature ${id} --json`);
    return renderCard(`S5，处理 ${id} 当前正式 Story 的交付、远端归档或覆盖恢复。`,
      [`${paths.featureRel}/AR/story.md`, `${paths.stateRel}`, ...(paths.source === 'system' ? [`${paths.fetchedRel}`] : [])],
      [paths.source === 'system' ? '确认交付去向后运行 `publish --archive`（逐件写回并读回），或按需 `publish --restore`。' : '本地需求确认只读交付门 `check --deliver` 后停在业务交付终点或进入获授权施工。'],
      '未获远端覆盖授权时停在确认问句；已有局部成功件重试沿同一 archive id 补足。',
      nextCmd);
  }
  if (s.stage === 'update') {
    const nxt = s.next === 'decide' ? `${cli} decide --feature ${id} --input <answer.json>`
      : s.next === 'import' ? `${cli} import --feature ${id}`
        : s.next === 'update --prepare' ? `${cli} update --feature ${id} --action prepare --result <materials|documents>`
          : s.next === 'update --restore' ? `${cli} update --feature ${id} --action restore`
            : s.next === 'update --close' ? `${cli} update --feature ${id} --action close`
              : s.next === 'update --status' ? `${cli} update --feature ${id} --action status`
                : `${cli} update --feature ${id} --action inputs`;
    const r = s.update_round;
    const updateGuidance = '先从本轮原件证明同件共同底稿，再比较本地稿和人稿。底稿缺证时保住两稿与未决位置。受影响的工程工作交当前原生持有者继续。';
    const goal = r
      ? (s.outcome === 'wait' && s.question?.startsWith('update-base')
        ? `update（${r.id}），等待确认同件共同底稿 B（${s.question}：confirm_base / no_confirmable_base）。${updateGuidance}`
        : s.next === 'update --restore' ? `update（${r.id}），存在恢复冲突，核对本地与开轮原貌后完成 restore。`
          : s.next === 'update --close' ? `update（${r.id}），前置合并、不变项表与复核均已就绪，可执行收口（update --action close）。`
            : `update（${r.id}，终点=${r.requested_result || '待定'}），先查明并处置未完项后再收口（禁止直接 close）。`)
      : `update，${updateGuidance}（按阶段状态推进 ${id}：${s.next}）。`;
    const inputs = r
      ? [`${paths.extensionDir}/devops/base/skills/story/phases/update.md（三方合并、不变项表与收口条件）`,
        `${r.record}（本轮记录与 comparison_bases）`, `${r.before}/（开轮只读原貌与共同底稿）`,
        ...(s.outcome === 'wait' && s.question?.startsWith('update-base')
          ? [`待确认底稿问答：question=${s.question}，basis=${s.basis}${Array.isArray(s.candidates) ? `，候选 ${s.candidates.length} 项` : ''}`]
          : []),
        ...(r.notes ? [`${r.notes}（本轮合并笔记）`] : [`${paths.featureRel}/AR/story-src/updates/${r.id}/update-notes.md（待建合并笔记）`])]
      : [`${paths.extensionDir}/devops/base/skills/story/phases/update.md`, paths.stateRel, ...s.evidence.slice(0, 3)];
    const outputs = r?.pending?.length
      ? [`待处置事项：${r.pending.join('；')}。`, `完成上述处置与复核后，再运行 \`${cli} update --feature ${id} --action close\`。`]
      : [`按 phases/update.md 完成取材、三方合并、不变项表与复核（系统单上游用 \`story.js fetch\`；本地单跳过上游取材）。`];
    return renderCard(goal, inputs, outputs, '未完结轮次不跨开新轮；S2/S5 原门不与本轮输入门混用。', nxt);
  }
function buildS6TaskCard(paths, s) {
  const cli = paths.cliCommand, id = paths.feature;
  const routingSentence = '/story init 发起本单开发。登记后按真实依赖继续施工、验证与收尾。已有请求或运行时，先取当前持有者的下一动作。只就影响业务结果的歧义或缺少的实际许可向有权人提问。';
  const usageHandoffSentence = '派实际工作前确认本轮起点。收到正式完成结果后，在交付、交回代码或新一轮改写之前，核本次使用记录已随成果写好。';
  const units = Array.isArray(s.progression?.units) ? s.progression.units : [];
  const stateByFid = new Map((s.cu_states ?? []).map(c => [c.unit?.feature_id, c]));
  const cuLines = units.length
    ? units.map(u => {
      const st = stateByFid.get(u.feature_id);
      const tag = st ? ` [${st.state}${st.phase ? `:${st.phase}` : ''}]` : '';
      const blkNote = st?.state === 'blocked' && st?.reason ? ` — ${st.reason}` : '';
      return `- ${u.feature_id}${tag}${blkNote}`;
    })
    : ['- 当前蓝图暂无已接受活动 CU（0 CU）'];

  if (s.outcome === 'complete') {
    const artLine = Array.isArray(s.openable_artifacts) && s.openable_artifacts.length
      ? [`可直接打开查看的交付产物：${s.openable_artifacts.join('、')}`]
      : ['所有活动 CU 已完成施工、验证与收尾，可核对各自归档产出。'];
    return renderCard(
      `S6，${s.reason || `${id} 全部活动施工单位已完成施工、验证与收尾`}（${routingSentence}）`,
      [`${paths.featureRel}/blueprint/component-blueprint.yaml`, ...cuLines],
      [...artLine, usageHandoffSentence],
      '不越权写远端；远端归档仅由用户主动发起 `/story archive <AR>`。',
      `${cli} status --feature ${id} --json`,
    );
  }
  if (s.outcome === 'blocked') {
    return renderCard(
      `S6 阻断：${s.reason || '存在原生阻断，需回责任方处理'}`,
      [`${paths.featureRel}/blueprint/component-blueprint.yaml`, ...cuLines],
      [`责任方：${s.owner || 'design'}；须先修复上述原生或复用缺口，不得强行推进施工。`],
      '作用域未通过原生核验时不新建 run，不假报完成。',
      `${cli} status --feature ${id} --json`,
    );
  }
  if (s.next === 'check:change-unit') {
    return renderCard(
      `S6，${s.reason || `为 ${id} 核对设计交接与活动 CU 准备状态`}（${routingSentence}）`,
      [`${paths.featureRel}/blueprint/component-blueprint.yaml`, ...cuLines],
      ['按原生 `check-change-unit.ts` 完成准备门与候选接收；若属合法无 CU 需求止于设计交接，不可造假 CU。'],
      '无已接受 CU 时止于原生准备核对。',
      s.next_public_command || `npx ts-node framework/harness/scripts/check-change-unit.ts --project-root . --blueprint ${id} --readiness --json`,
    );
  }
  const cur = s.current_cu_state ?? null;
  const cuFid = s.current_cu || '<cuFID>';
  const fRes = cur?.resolved ?? null;
  const curPhase = s.current_phase || 'plan';
  const nextCmd = s.next_public_command || `${cli} dispatch --feature ${cuFid} --story-feature ${id}`;
  const goalDesc = `S6，${routingSentence} 当前 CU \`${cuFid}\`（当前动作/阶段：${curPhase}）。`;
  const inputs = [
    `${paths.cliCommand} dispatch --feature ${cuFid} --phase ${curPhase} --story-feature ${id}（制备当前短请求与阶段义务卡）`,
    `${paths.extensionDir}/devops/base/hooks/shared/knowledge-task.mjs（裸原生 CU 只读 --read-obligations）`,
    ...(s.status_command ? [`原生 run 状态查询：\`${s.status_command}\``] : []),
    ...cuLines,
  ];
  const outputs = cur?.scope_owner === 'run' && cur?.run_id
    ? [`CU \`${cuFid}\` 已有活跃 run（run_id=${s.current_run_id}）；沿原生 \`goal-mode-entry.ts --next\` 继续当前 run，禁止跳回 Story 状态。`]
    : fRes?.scope === 'frozen'
      ? [`CU \`${cuFid}\` 已冻结（owner=${fRes.scope_owner ?? 'feature'}，phase_chain=${JSON.stringify(fRes.phase_chain ?? [])}，requested_results=${JSON.stringify(fRes.requested_results ?? [])}）；沿当前原生 \`harness-runner.ts\` 执行 \`${curPhase}\` 后按 \`--execute-verifier\` / \`--sync-closure\` 闭环，该 CU 交齐后再推进下一 CU。`]
      : s.next === 'prepare-run'
        ? [`CU \`${cuFid}\` 候选作用域已准备就绪（\`feature.yaml\`，\`completion_target=feature\`）；执行下面的 \`goal-mode-entry.ts --prepare-run\` 创建 run 并由 run 出生冻结，禁止重复 \`--prepare-scope\`。`]
        : s.next === 'freeze-scope'
          ? [`CU \`${cuFid}\` 独立 Feature 候选作用域已准备就绪（\`completion_target=request\`）；先按需投影再执行下面的只读冻结（\`--freeze-scope\`），禁止重复 \`--prepare-scope\`。`]
          : [`先运行 \`${cli} dispatch --feature ${cuFid} --story-feature ${id}\` 制备短请求、阶段义务卡与第一跳参数，再按返回的 \`next_public_command\` 准备作用域或建 run，不得手改 state 或回退全文 AR/story.md。`];
  return renderCard(
    goalDesc,
    inputs,
    [...outputs, usageHandoffSentence],
    '同源可复用阶段跳过；空链有有效工程结果时直接计完成，缺请求产物时按真实缺口停止交回。',
    nextCmd,
  );
}

  if (s.stage === 'S6') return buildS6TaskCard(paths, s);
  if (s.outcome === 'complete') {
    return renderCard(`${id} 已达到当前授权终点（stage=${s.stage}）。`, [s.evidence.join('、') || paths.stateRel], ['交付物与登记/回执已落盘，如需变更走 /story update。'], '未授权后继阶段不启动。', `${cli} status --feature ${id} --json`);
  }
  return renderCard(`${s.stage}，推进 ${id} 的当前门动作（${s.next}）。`, [s.evidence.slice(0, 4).join('、') || paths.stateRel], ['按当前阶段契约产出并核验对应权威对象。'], '仅执行已获授权范围内的阶段。', `${cli} status --feature ${id} --json`);
}

export function driveNext(projectRoot, feature, opts = {}) {
  const paths = resolveProjectPaths(projectRoot, feature);
  const loaded = loadStateForFeature(paths);
  if (!loaded.ok) return loaded;
  let initialized = false;
  let curState = loaded.state;
  if (!loaded.exists) {
    fs.mkdirSync(paths.inboxDir, { recursive: true });
    fs.mkdirSync(paths.srcDir, { recursive: true });
    if (!fs.existsSync(paths.inboxReadmePath) && fs.existsSync(INBOX_README_TEMPLATE)) fs.copyFileSync(INBOX_README_TEMPLATE, paths.inboxReadmePath);
    curState = { schema: 1, feature: paths.feature };
    atomicWriteJson(paths.statePath, curState);
    initialized = true;
  }
  const bpCache = { designRead: null, bpDoc: null };
  const evaluated = evaluateStatus(paths, curState, { ...opts, _bpCache: bpCache });
  if (opts?._bpCache && Array.isArray(bpCache.cuStates)) opts._bpCache.cuStates = bpCache.cuStates;
  return { ...evaluated.summary, initialized, card: buildTaskCard(paths, evaluated.derived, bpCache) };
}

export function previewNext(projectRoot, feature, opts = {}) {
  const paths = resolveProjectPaths(projectRoot, feature);
  const loaded = loadStateForFeature(paths);
  if (!loaded.ok) return loaded;
  const bpCache = { designRead: null, bpDoc: null };
  const evaluated = evaluateStatus(paths, loaded.state, { ...opts, _bpCache: bpCache });
  if (opts?._bpCache && Array.isArray(bpCache.cuStates)) opts._bpCache.cuStates = bpCache.cuStates;
  return { ...evaluated.summary, preview: true, initialized: false, card: buildTaskCard(paths, evaluated.derived, bpCache) };
}

export class CommandFailure extends Error {}

export function fail(msg) {
  process.stderr.write(`[story-cli] ${msg}\n`);
  throw new CommandFailure(msg);
}

export function readText(file) {
  try { return fs.readFileSync(file, 'utf-8').replace(/^\uFEFF/, ''); } catch { return null; }
}

export const isSystemRequirement = feature => String(feature ?? '').startsWith('AR');

export function readJson(file, fallback) {
  const t = readText(file);
  if (t === null) return fallback;
  try { return JSON.parse(t); } catch { return fallback; }
}

export const SHELL = (process.env.SHELL || process.platform !== 'win32') ? 'bash' : 'powershell';

export function shellArg(value) {
  const text = String(value);
  return SHELL === 'powershell' ? `'${text.replace(/'/g, "''")}'` : `'${text.replace(/'/g, "'\\''")}'`;
}

function compileIdShapes(contract) {
  const out = { drop: [], keep: [], problems: [] };
  for (const kind of ['keep']) {
    for (const shape of contract?.id_shapes?.[kind] ?? []) {
      try { out[kind].push(new RegExp(shape, 'g')); } catch {
        out.problems.push(`章节合同的 id_shapes.${kind}：「${shape}」不是合法正则——编号形态在建上下文时编译，编译不了的这一条判不了`);
      }
    }
  }
  return out;
}

function defaultProjectRoot() {
  for (let d = path.resolve(__dirname); ; d = path.dirname(d)) {
    if (fs.existsSync(path.join(d, 'framework.config.json'))) return d;
    if (d === path.dirname(d)) return path.join(__dirname, '..', '..', '..', '..', '..', '..', '..');
  }
}

function commonInputs(args) {
  const projectRoot = path.resolve(args.projectRoot ?? defaultProjectRoot());
  const contract = readJson(path.join(__dirname, '..', '..', 'contracts', 'story-chapters.json'), null);
  if (!contract) fail('contracts/story-chapters.json：章节合同读不到或不是合法 JSON——每条命令起手读它，读不出不降级成空');
  return { projectRoot, contract, idShapes: compileIdShapes(contract) };
}

export function requirementContext(projectRoot, featureDir, contract = commonInputs({ projectRoot }).contract) {
  const srcDir = path.join(featureDir, 'AR', 'story-src');
  return {
    projectRoot: path.resolve(projectRoot), contract, featureRoot: featureDir, srcDir, args: { feature: path.basename(featureDir) },
    storyPath: path.join(featureDir, 'AR', 'story.md'),
    flowPath: path.join(srcDir, 'story-flow.json'),
  };
}

export function createContext(args) {
  if (!args.feature) fail('缺 --feature');
  const { projectRoot, contract, idShapes } = commonInputs(args);
  if (!Array.isArray(contract.chapters) || !contract.chapters.length) {
    fail('contracts/story-chapters.json：chapters 为空或不是数组——章节是所有判据的前提，派生为空按合同损坏报');
  }
  const featureDir = featureRoot(projectRoot, args.feature);
  if (!fs.existsSync(featureDir)) {
    fail(`需求目录 ${featureDir} 不存在（工程根 ${projectRoot}，需求 ${args.feature}）：本命令读写的台账、正文与评审记录都在这个目录下`);
  }
  return { ...requirementContext(projectRoot, featureDir, contract), args, idShapes, scriptPath: path.join(__dirname, 'story-cli.mjs') };
}
