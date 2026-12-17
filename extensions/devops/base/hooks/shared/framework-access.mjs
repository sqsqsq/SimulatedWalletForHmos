#!/usr/bin/env node
/**
 * 读 Framework 原生能力的唯一入口：从显式工程根的 `framework/harness` 加载它安装的 ts-node，
 * 再 require 原生 TypeScript 模块。不复制框架实现、不另装运行器、不从维护源码导入。
 *
 * 同一进程对同一工程根只注册一次；harness 或其依赖缺失时抛错，错误里写明缺什么、怎么装。
 *
 * 命令行只读取、不写盘：
 *   node framework-access.mjs --project-root <根> --action blueprint --blueprint <id> --purpose draft|delivery
 *        [--consume <需求 id>]（给了就核蓝图的需求条目与设计依据引用了这个需求登记的材料）
 *        [--summary]（只核状态：同一读取与校验，输出省掉蓝图正文 blueprint，其余字段照旧）
 *        [--report-phases <阶段,阶段>]（给了就在每个施工单位上附原生阶段报告目录 phase_reports）
 *   node framework-access.mjs --project-root <根> --action feature --feature <原生 id> --phase <阶段>
 *        [--requirement-file <文件> | --requirement <原文>]（无 run 的 spec 恢复不出需求来源时给）
 *   node framework-access.mjs --project-root <根> --action sources  < 来源物化 JSON（stdin）
 *   node framework-access.mjs --project-root <根> --action feedback --blueprint <id> [--questioning-candidate <第7块给的工程相对 candidate.yaml>]  < blueprint-review-feedback@1（stdin）
 *   node framework-access.mjs --project-root <根> --action feedback-related --blueprint <id> --ref <反馈文件工程相对路径>  < feedback_id 列表（stdin）
 *   node framework-access.mjs --project-root <根> --action feature-identity --feature <逻辑 id> [--report-phases <阶段,阶段>]
 *   node framework-access.mjs --project-root <根> --action phase-evidence --feature <逻辑 id> --phases <有序阶段,阶段>
 *   node framework-access.mjs --project-root <根> --action story-review-visual --feature <逻辑需求 id>
 * 写动作（显式调用，只走原生接口）：
 *   node framework-access.mjs --project-root <根> --action change-unit-revise --blueprint <id>  < 原生 revisions 数组（stdin）
 * 输出 JSON；退出 0 正常，1 对象缺失、坏身份、过期、未准入、业务未就绪或忙（带原生 issues 与结果），2 参数、依赖或工具故障。
 */
import { spawnSync } from 'node:child_process';
import * as crypto from 'node:crypto';
import * as fs from 'node:fs';
import { createRequire } from 'node:module';
import * as os from 'node:os';
import * as path from 'node:path';
import { fileURLToPath } from 'node:url';
import { markdownLinks } from '../../skills/story/scripts/core/story-check.mjs';
import { parseYaml } from './yaml.mjs';

const loaded = new Map();

/**
 * @param {string} projectRoot 消费工程根（含 framework.config.json 与 framework/）
 * @returns {{ root: string, frameworkRoot: string, harness: string, require: (id: string) => any, module: (rel: string) => any }}
 */
export function loadNative(projectRoot) {
  const root = path.resolve(projectRoot);
  if (loaded.has(root)) return loaded.get(root);
  const frameworkRoot = path.join(root, 'framework');
  const harness = path.join(frameworkRoot, 'harness');
  const pkg = path.join(harness, 'package.json');
  if (!fs.existsSync(pkg)) throw new Error(`${root} 没有接入 Framework（缺 framework/harness/package.json）`);
  const req = createRequire(pkg);
  try {
    req('ts-node').register({ project: path.join(harness, 'tsconfig.json'), transpileOnly: true });
  } catch (e) {
    throw new Error(`Framework harness 的依赖不可用（${e?.code ?? e?.message ?? e}）：先在 ${harness} 下跑 npm install`);
  }
  const api = {
    root, frameworkRoot, harness,
    require: req,
    module: rel => req(path.join(harness, ...rel.split('/'))),
  };
  loaded.set(root, api);
  return api;
}

const rel = (root, p) => path.relative(root, p).split(path.sep).join('/');
const failure = (status, error) => ({ status, issues: [{ code: error?.code ?? 'error', message: String(error?.message ?? error) }] });

/** 蓝图的原生完整引用：整蓝图为目标，指向读到的那一版字节。 */
function blueprintRef(loaded, blueprintId) {
  const b = loaded.blueprint;
  return {
    artifact: 'component-blueprint@1', component_id: b.component_id, blueprint_id: blueprintId,
    revision: b.revision, source_fingerprint: b.source_fingerprint, artifact_sha256: loaded.artifactSha256,
    target: { kind: 'blueprint', id: blueprintId },
  };
}

/** 证据强度的高低：蓝图声明的不能高于来源本身能证明的。材料与人的原话都只证明读到了这些字节，
 *  不因整份是人工答复就升为 authoritative——原话支持什么、批准什么由实际内容与权限核。 */
const STRENGTH = { unknown: 0, inferred: 1, observed: 2, authoritative: 3 };

/**
 * 这一版蓝图采用了这个需求的来源没有：需求条目或设计依据至少引了一份本需求登记的材料，引用落在需求目录里的都是登记文件，
 * 声明来源的原字节与声明摘要一致、采用版本的文件与登记摘要一致，条目声明的证据强度不高于来源能证明的。
 * 支撑材料不必成为需求条目；需求内容是否被设计落实、没引的材料是不是漏了，由独立质询与审查判断。
 * `adopted` 是同一次读取得到的来源索引（`source_index`）。
 */
function scopeConsumption(projectRoot, adopted, requirement) {
  const issues = adopted.problems.map(message => ({ code: 'scope_source_invalid', message }));
  issues.push(...readSourceFiles(projectRoot, adopted.sources).problems.map(message => ({ code: 'scope_source_unreadable', message })));
  const own = adopted.requirements[0];
  issues.push(...readSourceFiles(projectRoot, [...(own?.files ?? []), ...adopted.projectFiles]).problems
    .map(message => ({ code: 'adopted_source_unreadable', message })));
  if (!own?.versions.length) {
    issues.push({ code: 'scope_item_not_consumed', message: `蓝图的需求条目与设计依据没有引用需求 ${requirement} 登记的材料` });
  } else {
    const roles = new Map(own.files.map(f => [f.path, f.role]));
    const guard = loadNative(projectRoot).module('scripts/utils/project-relative-path.ts');
    for (const s of adopted.sources) {
      let file;
      try {
        file = path.posix.normalize(guard.validateProjectRelativePath(loadNative(projectRoot).root, s.path.split('#')[0], 'source_ref'));
      } catch {
        continue;
      }
      if (!roles.has(file)) continue;
      // 人答文件在这里只作原话证据：条目或设计依据声明的强度高于 observed 时，
      // 不能由「整份是 answer」拿到授权，回真实原话与权限核。
      const most = 'observed';
      if ((STRENGTH[s.provenance?.evidence_strength] ?? 0) > STRENGTH[most]) {
        issues.push({ code: 'scope_item_not_consumed', item_id: s.item_id,
          message: `条目 ${s.item_id} 声明为 ${s.provenance?.evidence_strength}，来源 ${file} 只能证明 ${most}` });
      }
    }
  }
  return { status: issues.length ? 'unconsumed' : 'ok', issues };
}

/**
 * 读蓝图：draft 可返回未准入草稿与原生 issues，delivery 要求已准入。每次调用都按此刻的字节读，同一命令里的读者共用这一份结果。
 * 前后两次读到的蓝图或契约权威文件字节不同（期间被改写）报 stale，不消费混合对象。
 * `source_index` 是这一版蓝图实际依据的来源（`sourcesOf`，契约权威取这次原生完整检查的结论）；
 * 给了需求 id 时按它认采用版本，并一并回答 `consumption`：这一版蓝图的需求条目与设计依据引用了这个需求登记的材料没有。
 * 已准入时列出活动施工单位 `units`（原生枚举、去掉已被取代的）：身份、Feature 标识与原生目录（工程相对）；
 * 给了 `reportPhases` 时每个单位另带 `phase_reports: [{phase, dir}|{phase, error}]`（phaseReportsDir 的原生结果）。
 */
/** 蓝图是否满足进入 Story 成文的最小就绪条件（不要求施工级准入，但不放行零质询、空心视图流或含本端 blocker 的草稿）。 */
function storyGaps(blueprint, issues) {
  const gaps = (issues ?? []).filter(i => /^(?:blueprint_questioning_|app_lens_|blueprint_admission_self_asserted|blueprint_view_nodes_empty|blueprint_evolution_impact_no_changed_view|blueprint_runtime_|runtime_flow_)/.test(String(i?.id ?? i?.code ?? '')))
    .map(i => `${i.id ?? i.code}${i.path ? ` @${i.path}` : ''}：${i.message ?? ''}`);
  const views = Array.isArray(blueprint?.design_views) ? blueprint.design_views : [];
  if (!views.some(v => Array.isArray(v?.nodes) && v.nodes.length > 0)) {
    gaps.push('核心组件视图节点为空：先在蓝图补齐核心视图节点后再成文');
  }
  const q = blueprint?.review_summary?.questioning;
  if (q?.status !== 'complete') {
    gaps.push('尚未完成原生蓝图独立质询（review_summary.questioning.status 不是 complete）：按蓝图独立质询入口派发独立质询并登记回复后再成文');
  }
  for (const it of (Array.isArray(q?.items) ? q.items : []).filter(x => x?.disposition === 'blocker')) {
    gaps.push(`蓝图独立质询存在未清零 blocker（${it.question_id ?? it.scope_ref ?? '未编号'}）：${String(it.answer ?? it.question ?? '存在未清零阻断项').split(/\r?\n/)[0]}`);
  }
  return gaps;
}

export function readBlueprint(projectRoot, blueprintId, purpose = 'draft', consume = null, reportPhases = null) {
  const native = loadNative(projectRoot);
  const paths = native.module('scripts/utils/component-blueprint-path.ts');
  const check = native.module('scripts/check-component-blueprint.ts');
  let first;
  let checked;
  let bytes;
  try {
    first = paths.loadCanonicalBlueprint(native.root, blueprintId);
    bytes = authorityBytes(native, first.blueprint);
    checked = check.checkCanonicalComponentBlueprint(native.root, blueprintId);
  } catch (e) {
    return failure(e?.code === 'component_blueprint_missing' ? 'missing' : 'invalid', e);
  }
  if (checked.artifactSha256 !== first.artifactSha256) {
    return { status: 'stale', issues: [{ code: 'blueprint_changed_while_reading', message: '读取期间蓝图被改写，重新读取' }] };
  }
  const admitted = !(checked.issues ?? []).some(i => i?.severity === 'BLOCKER');
  let last;
  try {
    last = paths.loadCanonicalBlueprint(native.root, blueprintId);
  } catch (e) {
    return failure('stale', e);
  }
  if (last.artifactSha256 !== first.artifactSha256) {
    return { status: 'stale', issues: [{ code: 'blueprint_changed_while_reading', message: '读取期间蓝图被改写，重新读取' }] };
  }
  if (!sameBytes(bytes, authorityBytes(native, last.blueprint))) {
    return { status: 'stale', issues: [{ code: 'contract_authority_changed_while_reading', message: '读取期间契约权威文件被改写，重新读取' }] };
  }
  const requirement = consume ?? blueprintId;
  const sourceIndex = sourcesOf(native, checked.blueprint, requirement,
    { issues: checked.issues ?? [], bytes, canonicalPath: checked.canonicalPath });
  const out = {
    status: 'ok', canonical_path: rel(native.root, checked.canonicalPath), blueprint: checked.blueprint,
    blueprint_ref: blueprintRef(checked, blueprintId), admitted, issues: checked.issues ?? [],
    projection: readProjection(native, checked, blueprintId), units: admitted ? activeUnits(native, projectRoot, blueprintId, reportPhases) : [],
    source_index: sourceIndex,
    ...(purpose === 'draft' && consume ? { story_gaps: storyGaps(checked.blueprint, checked.issues ?? []) } : {}),
    ...(consume ? { consumption: scopeConsumption(projectRoot, sourceIndex, consume) } : {}),
  };
  if (purpose === 'delivery' && !admitted) out.status = 'not_admitted';
  return out;
}

/** 核对阶段报告当前字节是否缺项及是否来自原生已签收的 `verifier-format-repair` handback（供 C08 对齐，不另立门）。 */
export function inspectVerifierReportRepair(projectRoot, feature, phase, subject, reportAbs, text) {
  const native = loadNative(projectRoot);
  try {
    const ve = native.module('scripts/utils/verifier-evidence.ts');
    const se = native.module('scripts/utils/session-execution-handoff.ts');
    const { featureFilePath } = native.module('config.ts');
    const parsed = ve.parseVerifierEvidenceText({
      feature,
      phase,
      currentSubject: subject,
      text,
      mdAbs: reportAbs,
      mdRel: rel(native.root, reportAbs),
    });
    let gaps = [];
    if (parsed?.ok && parsed.evidence) {
      gaps = ve.verifierReportItemGaps({
        projectRoot: native.root,
        frameworkRoot: native.frameworkRoot,
        feature,
        phase,
        currentSubject: subject,
      }, parsed.evidence) ?? [];
    }
    const reportsDir = path.dirname(reportAbs);
    const runsDir = featureFilePath(native.root, feature, 'goal-runs');
    const phased = fs.existsSync(runsDir)
      ? fs.readdirSync(runsDir, { withFileTypes: true })
        .filter(e => e.isDirectory() && /^[a-zA-Z0-9-]+$/.test(e.name))
        .map(e => path.join(runsDir, e.name))
        .filter(dir => fs.existsSync(path.join(dir, 'phases', `${phase}-verifier-format-repair`)))
      : [];
    const runDirs = [se.standaloneVerifierRunDir(reportsDir, subject), ...phased];
    let acceptedHandback = false;
    let handbackPreimageSha = null;
    for (const runDir of runDirs) {
      if (!fs.existsSync(runDir)) continue;
      for (const hb of se.stageVerifierHandbacks(runDir, { feature, phase, subject_id: subject }, reportAbs)) {
        if (hb?.bytes?.toString('utf8') === text) {
          acceptedHandback = true;
          handbackPreimageSha = hb.publicPreimageSha256 ?? null;
          break;
        }
      }
      if (acceptedHandback) break;
    }
    return {
      status: 'ok',
      parsed_ok: Boolean(parsed?.ok),
      verdict: parsed?.evidence?.verdict ?? null,
      complete: Boolean(parsed?.ok) && gaps.length === 0,
      gaps,
      accepted_handback: acceptedHandback,
      handback_preimage_sha256: handbackPreimageSha,
    };
  } catch (e) {
    return {
      status: 'unavailable',
      parsed_ok: false,
      verdict: null,
      complete: true,
      gaps: [],
      accepted_handback: false,
      handback_preimage_sha256: null,
      error: String(e?.message ?? e),
    };
  }
}

/** 按指定蓝图候选对象解析采用来源、契约权威、工程文件与未决缺口，不回退盘面旧正式版。 */
export function sourcesForBlueprintCandidate(projectRoot, blueprintId, draft, { canonicalPath = null, issues = [] } = {}) {
  const native = loadNative(projectRoot);
  const resolvedCanonical = canonicalPath ?? native.module('scripts/utils/component-blueprint-path.ts').componentBlueprintPath(native.root, blueprintId);
  const bytes = authorityBytes(native, draft);
  return sourcesOf(native, draft, blueprintId, { issues, bytes, canonicalPath: resolvedCanonical });
}

/** 蓝图 CU 推进与活跃 run 只读判定：直接复用原生 `deriveChangeUnitReadySet` 与 `deriveChangeUnitProgressionDecision`，不静默吞错。 */
export function cuProgression(projectRoot, blueprintId) {
  const bpRead = readBlueprint(projectRoot, blueprintId, 'delivery');
  if (bpRead.status !== 'ok') {
    return {
      status: bpRead.status,
      error: (bpRead.issues ?? []).map(i => i?.message).filter(Boolean).join('；') || bpRead.status,
      owner: 'design',
      blueprint: bpRead,
      units: [],
      ready: [],
      completion_by_id: {},
      active_runs: [],
      corrupt_runs: [],
      all_completed: false,
      decision: null,
      prep_entry: null,
    };
  }
  const native = loadNative(projectRoot);
  try {
    const { deriveChangeUnitReadySet } = native.module('scripts/utils/change-unit-ready-set.ts');
    const { inspectActiveChangeUnitRuns, deriveChangeUnitProgressionDecision } = native.module('scripts/utils/change-unit-progress-loop.ts');
    const { evaluateDesignPreparationEntry } = native.module('scripts/utils/change-unit-design-preparation.ts');
    const readySet = deriveChangeUnitReadySet(native.root, blueprintId);
    const unitArtifacts = (readySet.units ?? []).map(item => item.changeUnit ?? item);
    const runInsp = inspectActiveChangeUnitRuns(native.root, unitArtifacts);
    const decision = deriveChangeUnitProgressionDecision(readySet, runInsp);
    const prepEntry = evaluateDesignPreparationEntry(native.root, blueprintId);
    const completionById = {};
    for (const [k, v] of readySet.completionById?.entries?.() ?? []) completionById[k] = v;
    return {
      status: 'ok',
      error: null,
      owner: null,
      blueprint: bpRead,
      units: unitArtifacts.map(u => ({
        change_unit_id: u.change_unit_id,
        blueprint_id: u.blueprint_id,
        priority: u.priority,
        feature_id: readySet.completionById?.get?.(u.change_unit_id)?.featureId ?? `${u.blueprint_id}--${u.change_unit_id}`,
        design_refs: u.design_refs ?? [],
        dependencies: u.dependencies ?? [],
      })),
      ready: (readySet.ready ?? []).map(u => ({
        change_unit_id: u.change_unit_id,
        feature_id: readySet.completionById?.get?.(u.change_unit_id)?.featureId ?? `${u.blueprint_id}--${u.change_unit_id}`,
        priority: u.priority,
      })),
      completion_by_id: completionById,
      active_runs: runInsp.active ?? [],
      corrupt_runs: runInsp.corrupt ?? [],
      all_completed: Boolean(readySet.allCompleted),
      decision: {
        action: decision.action,
        reasons: decision.reasons ?? [],
        active_run: decision.activeRun ?? null,
        selected: decision.selected ? {
          change_unit_id: decision.selected.change_unit_id,
          feature_id: completionById[decision.selected.change_unit_id]?.featureId ?? `${decision.selected.blueprint_id}--${decision.selected.change_unit_id}`,
          priority: decision.selected.priority,
        } : null,
      },
      prep_entry: prepEntry ? { can_enter: Boolean(prepEntry.canEnter), reasons: prepEntry.reasons ?? [] } : null,
    };
  } catch (e) {
    return { ...failure('invalid', e), error: String(e?.message ?? e), owner: 'design', blueprint: bpRead, units: [], ready: [], completion_by_id: {}, active_runs: [], corrupt_runs: [], all_completed: false, decision: null, prep_entry: null };
  }
}

/** 复用空链作用域只读校验：只保留原生 `resolveEffectiveScopeSource` + `verifyReusedExecutionScope` 义务结果，具体实物与闭环交 `verifyCuDeliverables` 统一核验。 */
export function verifyReusedScope(projectRoot, feature, { goalRunId = undefined } = {}) {
  const native = loadNative(projectRoot);
  try {
    const { resolveEffectiveScopeSource } = native.module('scripts/utils/goal-run-creation.ts');
    const { verifyReusedExecutionScope } = native.module('scripts/utils/verify-feature-completion.ts');
    const { executionScopeFingerprint } = native.module('scripts/utils/execution-scope.ts');
    const resolvedScope = resolveEffectiveScopeSource(native.root, feature, goalRunId);
    if (!resolvedScope?.scope) {
      return { status: 'not_frozen', complete: false, reasons: ['范围尚未冻结'], scope: null, run_id: resolvedScope?.run_id ?? null };
    }
    const res = verifyReusedExecutionScope(native.root, feature, resolvedScope.scope);
    const reasons = [...(res.reasons ?? [])];
    const chain = Array.isArray(resolvedScope.scope.phase_chain) ? resolvedScope.scope.phase_chain : [];
    const reqResults = Array.isArray(resolvedScope.scope.requested_results) ? resolvedScope.scope.requested_results : [];
    const reusedPhases = Array.isArray(resolvedScope.scope.reused_phases) ? [...resolvedScope.scope.reused_phases] : [];
    const reusedProducers = {};
    for (const r of reusedPhases) {
      if (!r || typeof r === 'string' || !r.phase) continue;
      const refs = Array.isArray(r.evidence_refs) ? r.evidence_refs : [];
      const runRef = refs.find(ref => typeof ref?.run_id === 'string' && ref.run_id.trim());
      reusedProducers[r.phase] = { run_id: runRef ? runRef.run_id.trim() : null };
    }
    return {
      status: 'ok',
      complete: Boolean(res.complete) && reasons.length === 0,
      reasons,
      completion_target: resolvedScope.scope.completion_target ?? null,
      phase_chain: [...chain],
      reused_phases: reusedPhases,
      reused_phase_producers: reusedProducers,
      obligations: Array.isArray(resolvedScope.scope.obligations) ? [...resolvedScope.scope.obligations] : [],
      requested_results: [...reqResults],
      run_id: resolvedScope.run_id ?? null,
      scope_fingerprint: executionScopeFingerprint(resolvedScope.scope),
    };
  } catch (e) {
    return { ...failure('invalid', e), complete: false, reasons: [String(e?.message ?? e)] };
  }
}

const IMG_PATH_RE = /\.(?:png|jpe?g|webp|gif)$/i;
const BOUND_IMG_TOKEN_RE = /(?<![A-Za-z0-9_./\\-])([A-Za-z0-9_./\\-]+\.(?:png|jpe?g|webp|gif))(?![A-Za-z0-9_./\\-])/gi;
const MD_IMG_LINK_RE = /!?\[[^\]]*\]\(([^)\s]+)\)/g;

function extractBoundImagePaths(nativeRoot, boundText, baseDir = null) {
  const out = new Set();
  if (!boundText) return out;
  const addCandidate = (raw, allowBaseDir) => {
    const clean = String(raw ?? '').trim().replace(/^['"`<]|['"`>]$/g, '').split(/[?#]/)[0];
    if (!clean || /^[a-z][a-z0-9+.-]*:/i.test(clean) || !IMG_PATH_RE.test(clean)) return;
    if (allowBaseDir && baseDir && !path.isAbsolute(clean)) {
      const rootAbs = path.resolve(nativeRoot, clean);
      const fromBaseAbs = path.resolve(baseDir, clean);
      const chosen = !fs.existsSync(rootAbs) && fs.existsSync(fromBaseAbs) ? fromBaseAbs : rootAbs;
      const norm = normRelPath(nativeRoot, chosen);
      if (norm) out.add(norm);
      return;
    }
    const normRoot = normRelPath(nativeRoot, clean);
    if (normRoot) out.add(normRoot);
  };
  for (const m of String(boundText).matchAll(MD_IMG_LINK_RE)) addCandidate(m[1], true);
  for (const m of String(boundText).matchAll(BOUND_IMG_TOKEN_RE)) addCandidate(m[1], false);
  return out;
}

function normRelPath(root, p) {
  if (!p) return null;
  const abs = path.isAbsolute(p) ? p : path.resolve(root, String(p));
  return path.posix.normalize(path.relative(root, abs).replace(/\\/g, '/'));
}

function compareBidirectional(label, expected, actual, reasons) {
  const exp = [...new Set(expected.map(String))];
  const act = [...new Set(actual.map(String))];
  const missing = exp.filter(x => !act.includes(x));
  const extra = act.filter(x => !exp.includes(x));
  if (missing.length || extra.length) {
    const parts = [
      ...(missing.length ? [`缺少 ${missing.join(', ')}`] : []),
      ...(extra.length ? [`多出 ${extra.join(', ')}`] : []),
    ];
    reasons.push(`${label}不一致（显式=${exp.join(',') || '无'}，已定=${act.join(',') || '无'}：${parts.join('；')}）`);
  }
}

function compareImpactJudgement(ownerLabel, recordedImpact, { impactBehaviorChange = null, impactBasis = null } = {}, reasons, unverifiableMsg = null) {
  if (impactBehaviorChange === null || impactBehaviorChange === undefined) return { unverifiable: false };
  const expBool = Boolean(impactBehaviorChange);
  if (!recordedImpact || typeof recordedImpact.user_visible_behavior_change !== 'boolean') {
    reasons.push(unverifiableMsg || `${ownerLabel} 未记录可核的业务影响判断（request_impact），无法核实显式 --impact-behavior-change=${expBool}`);
    return { unverifiable: true };
  }
  if (recordedImpact.user_visible_behavior_change !== expBool) {
    reasons.push(`显式 --impact-behavior-change=${expBool} 反转了 ${ownerLabel} 已定影响判断（${recordedImpact.user_visible_behavior_change}）`);
  }
  if (Array.isArray(impactBasis) && impactBasis.length) {
    const recBasis = Array.isArray(recordedImpact.basis)
      ? recordedImpact.basis.flatMap(b => (typeof b === 'string' ? [b]
        : [...(Array.isArray(b?.source_refs) ? b.source_refs : []), ...(Array.isArray(b?.dependencies) ? b.dependencies.map(d => d?.path) : []), b?.path]))
        .filter(Boolean).map(s => String(s).replace(/\\/g, '/').trim()).filter(Boolean)
      : [];
    if (recBasis.length) {
      const changed = impactBasis.map(s => String(s).replace(/\\/g, '/').trim()).filter(Boolean)
        .filter(x => !recBasis.some(r => r === x || r.endsWith(`/${x}`) || x.endsWith(`/${r}`)));
      if (changed.length) reasons.push(`显式 --impact-basis（${changed.join('、')}）与 ${ownerLabel} 已固定影响依据不一致`);
    }
  }
  return { unverifiable: false };
}

/**
 * 统一比对显式请求参数与已有持有者/父单/候选的已定约束（A 组单一实现）。
 * 保持各持有者各自的不可核实语义，不在调用方复制比对分支。
 */
export function compareExplicitRequest(projectRoot, ownerLabel, actual, expected = {}) {
  const {
    expectedRequirementPath = null, requirement = null, uxPaths = undefined,
    expectedPhases = null, expectedResults = null, completionTarget = null,
    impactBehaviorChange = null, impactBasis = null,
  } = expected;
  const explicitUx = actual.checkUx !== false && Array.isArray(uxPaths) ? uxPaths.map(s => String(s ?? '').trim()).filter(Boolean) : [];
  const hasExplicit = Boolean(
    expectedRequirementPath || requirement || explicitUx.length
    || (Array.isArray(expectedPhases) && expectedPhases.length)
    || (Array.isArray(expectedResults) && expectedResults.length)
    || completionTarget
    || (impactBehaviorChange !== null && impactBehaviorChange !== undefined),
  );
  if (!hasExplicit) return { has_explicit_request: false, mismatch: false, unverifiable: false, reasons: [] };
  if (expectedRequirementPath && requirement) {
    return { has_explicit_request: true, mismatch: true, unverifiable: false, reasons: ['expectedRequirementPath 与 requirement 互斥，禁止同时传入'] };
  }

  const native = loadNative(projectRoot);
  const { isRepeatedRequirement, resolveRequirementInput } = native.module('scripts/utils/goal-manifest.ts');
  const reasons = [];
  let unverifiable = false;
  const sourceFiles = (actual.sourceFiles ?? []).map(p => normRelPath(native.root, p)).filter(Boolean);
  const fixedReqRel = normRelPath(native.root, actual.fixedReqPath);
  const reqText = typeof actual.reqText === 'string' && actual.reqText ? actual.reqText : null;

  if (expectedRequirementPath) {
    const expRel = normRelPath(native.root, expectedRequirementPath);
    if (actual.strictFileMatch) {
      if (fixedReqRel !== expRel) {
        reasons.push(`${ownerLabel} 绑定需求为 ${actual.fixedReqPath ?? '缺失'}，与当前显式 --requirement-file ${expRel} 不一致`);
      }
    } else {
      let resolvedInp = null;
      let resolveErr = null;
      try { resolvedInp = resolveRequirementInput({ projectRoot: native.root, requirementFile: expectedRequirementPath }); } catch (e) { resolveErr = String(e?.message ?? e); }
      if (resolveErr) {
        reasons.push(`显式 --requirement-file（${expRel}）读取失败：${resolveErr}`);
      } else {
        if (sourceFiles.length) {
          const inpSources = (resolvedInp?.sources ?? []).map(p => normRelPath(native.root, p)).filter(Boolean);
          if (!sourceFiles.includes(expRel) && !inpSources.some(s => sourceFiles.includes(s))) {
            reasons.push(`显式 --requirement-file（${expRel}）不在 ${ownerLabel} 绑定来源文件中（${sourceFiles.join('、')}）`);
          }
        } else if (fixedReqRel) {
          if (fixedReqRel !== expRel) reasons.push(`显式 --requirement-file（${expRel}）与 ${ownerLabel} 绑定原件（${fixedReqRel}）不一致`);
        } else if (reqText) {
          unverifiable = true;
          reasons.push(`${ownerLabel} 绑定了内联需求或缺少 requirement_source_files，无法将显式 --requirement-file（${expRel}）确认为同一来源`);
        } else {
          unverifiable = true;
          reasons.push(`${ownerLabel} 未保存可核的需求绑定来源或正文，无法确认显式 --requirement-file（${expRel}）与原授权一致`);
        }
        if (resolvedInp?.text && reqText && !isRepeatedRequirement(reqText, resolvedInp.text)) {
          reasons.push(`显式 --requirement-file（${expRel}）正文与 ${ownerLabel} 已绑定需求不一致`);
        }
      }
    }
  }

  if (requirement) {
    const resolvedInline = actual.strictFileMatch ? String(requirement) : resolveRequirementInput({ projectRoot: native.root, requirement: String(requirement) }).text;
    if (sourceFiles.length || fixedReqRel) {
      reasons.push(`${ownerLabel} 绑定了来源文件（${sourceFiles.length ? sourceFiles.join('、') : fixedReqRel}），与显式内联 --requirement 来源不一致`);
    } else if (reqText) {
      if (!isRepeatedRequirement(reqText, resolvedInline)) reasons.push(`显式 --requirement 正文与 ${ownerLabel} 绑定需求不一致`);
    } else if (actual.inlineUnverifiableMsg) {
      unverifiable = true;
      reasons.push(actual.inlineUnverifiableMsg);
    }
  }

  if (explicitUx.length) {
    let boundText = reqText ?? '';
    let boundBaseDir = null;
    if (fixedReqRel) {
      const abs = path.resolve(native.root, fixedReqRel);
      boundBaseDir = path.dirname(abs);
      if (!boundText && fs.existsSync(abs) && fs.statSync(abs).isFile()) {
        try { boundText = fs.readFileSync(abs, 'utf8'); } catch {}
      }
    }
    const boundUxSet = new Set();
    for (const sf of sourceFiles) if (IMG_PATH_RE.test(sf)) boundUxSet.add(sf);
    for (const extracted of extractBoundImagePaths(native.root, boundText, boundBaseDir)) boundUxSet.add(extracted);
    const hasBoundUxEvidence = Boolean(boundText || sourceFiles.length);
    const expNormList = explicitUx.map(rawUx => ({ raw: rawUx, rel: normRelPath(native.root, rawUx) || rawUx.replace(/\\/g, '/') }));
    const expNormSet = new Set(expNormList.map(x => x.rel));
    if (!hasBoundUxEvidence) {
      unverifiable = true;
      reasons.push(`${ownerLabel} 缺少可核的已绑定附件或需求原件，无法核实显式 --ux（${expNormList.map(x => x.rel).join('、')}）`);
    } else {
      const added = expNormList.filter(x => !boundUxSet.has(x.rel)).map(x => x.rel);
      const removed = [...boundUxSet].filter(p => !expNormSet.has(p));
      if (added.length) {
        reasons.push(`显式 --ux（${added.join('、')}）不在 ${ownerLabel} 已绑定附件集合中，禁止静默沿用旧范围`);
      }
      if (removed.length) {
        reasons.push(`显式 --ux 删减了 ${ownerLabel} 已绑定附件（${removed.join('、')}），禁止静默沿用旧范围`);
      }
      if (!added.length && !removed.length) {
        for (const item of expNormList) {
          const abs = path.isAbsolute(item.raw) ? item.raw : path.resolve(native.root, item.raw);
          if (item.rel.startsWith('..') || !fs.existsSync(abs) || !fs.statSync(abs).isFile()) {
            reasons.push(`显式 --ux 附件原件不存在或不可读：${item.rel}`);
          }
        }
      }
    }
  }

  if (completionTarget) {
    if (!actual.completionTarget) {
      unverifiable = true;
      reasons.push(actual.targetUnverifiableMsg || `${ownerLabel} 未记录可核的完成目标（completion_target），无法核实显式 --completion-target（${completionTarget}）`);
    } else if (completionTarget !== actual.completionTarget) {
      reasons.push(`显式 --completion-target（${completionTarget}）与 ${ownerLabel} 完成目标（${actual.completionTarget}）不一致`);
    }
  }
  if (Array.isArray(expectedResults) && expectedResults.length) {
    if (Array.isArray(actual.requestedResults)) {
      compareBidirectional(`显式 --requested-results 与 ${ownerLabel} 目标结果`, expectedResults, actual.requestedResults, reasons);
    } else {
      unverifiable = true;
      reasons.push(actual.resultsUnverifiableMsg || `${ownerLabel} 缺少生效目标结果，无法核实显式 --requested-results`);
    }
  }
  if (compareImpactJudgement(ownerLabel, actual.impact ?? null, { impactBehaviorChange, impactBasis }, reasons, actual.impactUnverifiableMsg).unverifiable) {
    unverifiable = true;
  }
  if (Array.isArray(expectedPhases) && expectedPhases.length) {
    if (Array.isArray(actual.requestedPhases)) {
      compareBidirectional(`显式 --requested-phases 与 ${ownerLabel} 原请求阶段`, expectedPhases, actual.requestedPhases, reasons);
    } else {
      unverifiable = true;
      reasons.push(actual.phasesUnverifiableMsg || `${ownerLabel} 原生冻结记录未保存原始 requested_phases（禁止从可变候选或 phase_chain/reused_phases 反推），无法核实显式 --requested-phases（${expectedPhases.join(',')}）；无显式变化请不重传该字段以续原件，或按原生查询/修订入口处理`);
    }
  }
  return { has_explicit_request: true, mismatch: reasons.length > 0, unverifiable, reasons };
}

/**
 * 核验已完成 CU 的原生完成载体（`inspectCompletionRecord`），返回真实 run_id、scope 与各阶段生产者。
 */
export function inspectCompletedCuCarrier(projectRoot, feature, comp) {
  const empty = (verdict, reasons) => ({
    ok: false, verdict, reasons, drift: [], later_runs: [],
    scope_source: null, run_id: null, scope: null, completion: null, phase_producers: {},
  });
  if (!comp || comp.state !== 'VALID') return empty(comp?.state ?? 'ABSENT', comp?.reasons ?? ['CU 尚未达到原生 VALID 完成状态']);
  const native = loadNative(projectRoot);
  try {
    const { inspectCompletionRecord } = native.module('scripts/utils/verify-feature-completion.ts');
    const insp = inspectCompletionRecord({
      projectRoot: native.root, feature, expectedTrack: comp.expectedTrack,
      expectedChain: comp.expectedChain, frameworkRoot: native.frameworkRoot,
    });
    const completion = insp?.completion ?? null;
    const scopeSource = completion?.scope_source ?? (completion?.run_id ? 'run' : 'feature');
    const phaseProducers = {};
    for (const p of completion?.phases ?? []) {
      if (p?.phase) phaseProducers[p.phase] = { run_id: p.run_id ?? null, attempt: p.attempt ?? null, gate_fingerprint: p.gate_fingerprint ?? null, receipt_sha256: p.receipt_sha256 ?? null };
    }
    const drift = Array.isArray(insp?.drift) ? insp.drift : [];
    const laterRuns = Array.isArray(insp?.laterRuns) ? insp.laterRuns : [];
    const reasons = [
      ...(Array.isArray(insp?.reasons) ? insp.reasons : []),
      ...drift.map(d => `${d.phase} 完成记录漂移（${d.class}）：${d.detail}`),
      ...(laterRuns.length ? [`存在晚于完成凭证的未终局运行：${laterRuns.join('、')}`] : []),
    ];
    return {
      ok: insp?.verdict === 'VALID' && drift.length === 0 && laterRuns.length === 0,
      verdict: insp?.verdict ?? 'INVALID', reasons, drift, later_runs: laterRuns,
      scope_source: scopeSource, run_id: scopeSource === 'feature' ? null : (completion?.run_id ?? null),
      scope: insp?.scope ?? null, completion, phase_producers: phaseProducers,
    };
  } catch (e) {
    return empty('INVALID', [`读取完成原件失败：${String(e?.message ?? e)}`]);
  }
}

/** 已有持有者（已完成 / 已冻结 Feature / 已有 run）的显式同件比对；无显式变化时零开销放行。 */
export function compareOwnerRequest(projectRoot, feature, {
  effectiveRunId = null, boundRun = null, boundRequirementPath = null, ...expected
} = {}) {
  const native = loadNative(projectRoot);
  let effScope = null;
  try { effScope = native.module('scripts/utils/goal-run-creation.ts').resolveEffectiveScopeSource(native.root, feature, effectiveRunId || undefined)?.scope ?? null; } catch { effScope = null; }
  let resolvedReqPath = boundRequirementPath;
  if (!resolvedReqPath && effScope?.request?.requirement_basis) {
    const hits = bindingDepFiles(native, effScope.request.requirement_basis, { resolveRel: true });
    if (hits.length === 1) resolvedReqPath = hits[0];
  }
  const ownerLabel = effectiveRunId ? `run ${effectiveRunId}` : `冻结特征 ${feature}`;
  return compareExplicitRequest(projectRoot, ownerLabel, {
    sourceFiles: Array.isArray(boundRun?.manifest?.requirement_source_files) ? boundRun.manifest.requirement_source_files : [],
    fixedReqPath: resolvedReqPath,
    reqText: boundRun?.manifest?.requirement ?? null,
    completionTarget: effScope?.completion_target ?? null,
    requestedPhases: Array.isArray(effScope?.requested_phases) && effScope.requested_phases.length ? effScope.requested_phases : null,
    requestedResults: effScope ? (effScope.requested_results ?? []) : null,
    impact: effScope?.request_impact ?? null,
    inlineUnverifiableMsg: `${ownerLabel} 未保存可核的原始内联需求正文，无法确认显式 --requirement 与原授权一致`,
  }, expected);
}

/** 只读检查 `<cu>/feature.yaml` 中的活跃候选 `execution_scope`（仅用于未归属首次制备分支）。 */
export function inspectScopeCandidate(projectRoot, feature, expected = {}) {
  const native = loadNative(projectRoot);
  const { expectedRequirementPath = null, requirement = null } = expected;
  const hasExplicit = Boolean(
    expectedRequirementPath || requirement
    || (Array.isArray(expected.expectedPhases) && expected.expectedPhases.length)
    || (Array.isArray(expected.expectedResults) && expected.expectedResults.length)
    || expected.completionTarget
    || (expected.impactBehaviorChange !== null && expected.impactBehaviorChange !== undefined),
  );
  const empty = {
    status: 'ok', exists: false, valid: false, matches_authorization: false, has_explicit_request: hasExplicit,
    unresolved: [], phase_chain: [], reused_phases: [], requested_phases: [], requested_results: [],
    completion_target: null, requirement_path: null, mismatch_reasons: [],
  };
  if (expectedRequirementPath && requirement) {
    const msg = 'inspectScopeCandidate 的 expectedRequirementPath 与 requirement 互斥，禁止同时传入';
    return { ...empty, status: 'invalid', issues: [{ code: 'requirement_input_conflict', message: msg }], mismatch_reasons: [msg] };
  }
  try {
    const { featureTrackDeclPath, resolveFeatureExecutionScope } = native.module('scripts/utils/feature-track.ts');
    const { resolveWorkflowSpec } = native.module('workflow-loader.ts');
    const { resolveRequirementInput } = native.module('scripts/utils/goal-manifest.ts');
    const { executionCompletionPhases } = native.module('scripts/utils/execution-scope.ts');

    const declPath = featureTrackDeclPath(native.root, feature);
    const declRel = rel(native.root, declPath);
    const raw = fs.existsSync(declPath) ? parseYaml(fs.readFileSync(declPath, 'utf8')) : null;
    const hasExecScope = Boolean(raw && typeof raw === 'object' && raw.execution_scope);
    const reqSpec = hasExecScope ? (raw.execution_scope.request ?? {}) : {};
    const binding = hasExecScope ? (reqSpec.requirement_basis ?? null) : null;
    const depPaths = binding ? bindingDepFiles(native, binding, { resolveRel: true }) : [];
    const reqPath = depPaths.length === 1 ? depPaths[0] : null;
    const candReqPhases = Array.isArray(reqSpec.requested_phases) ? reqSpec.requested_phases.map(String) : [];
    const candReqResults = Array.isArray(reqSpec.requested_results) ? reqSpec.requested_results.map(String) : [];
    const candTarget = reqSpec.completion_target ?? null;

    let resolvedScope = null;
    let candParseError = null;
    if (hasExecScope) {
      let candReqText;
      const reqLookupPath = requirement ? null : (reqPath || (expectedRequirementPath ? String(expectedRequirementPath) : null));
      if (requirement) candReqText = resolveRequirementInput({ requirement: String(requirement), projectRoot: native.root }).text;
      else if (reqLookupPath && fs.existsSync(path.resolve(native.root, reqLookupPath))) {
        try { candReqText = resolveRequirementInput({ requirementFile: reqLookupPath, projectRoot: native.root }).text; } catch { candReqText = undefined; }
      }
      try {
        resolvedScope = resolveFeatureExecutionScope(native.root, feature, resolveWorkflowSpec(native.root, { frameworkRoot: native.frameworkRoot }), native.frameworkRoot, candReqText);
      } catch (e) { candParseError = `${declRel} 候选作用域解析失败：${String(e?.message ?? e)}`; }
    }

    const unresolved = Array.isArray(resolvedScope?.unresolved) ? [...resolvedScope.unresolved] : [];
    const mismatchReasons = [];
    if (hasExecScope) {
      if (candParseError) mismatchReasons.push(candParseError);
      else if (!resolvedScope) mismatchReasons.push(`${declRel} 未生成有效 workflow 1.2 execution_scope`);
      else {
        for (const u of unresolved) mismatchReasons.push(`${declRel} 存在未决义务 ${u.obligation_id}（owner=${u.owner}）：${u.reason}`);
        const boundInline = typeof binding?.inline_text === 'string' ? binding.inline_text : (typeof binding?.text === 'string' ? binding.text : null);
        const cmp = compareExplicitRequest(projectRoot, declRel, {
          strictFileMatch: true, checkUx: false,
          fixedReqPath: reqPath, reqText: boundInline,
          completionTarget: candTarget, requestedPhases: candReqPhases, requestedResults: candReqResults,
          impact: resolvedScope.request_impact ?? reqSpec.impact ?? null,
        }, expected);
        mismatchReasons.push(...cmp.reasons);
      }
    }

    return {
      status: 'ok', exists: hasExecScope, valid: Boolean(hasExecScope && resolvedScope && !candParseError),
      matches_authorization: Boolean(hasExecScope && resolvedScope && !candParseError && mismatchReasons.length === 0),
      has_explicit_request: hasExplicit, unresolved,
      phase_chain: Array.isArray(resolvedScope?.phase_chain) ? [...resolvedScope.phase_chain] : [],
      reused_phases: (resolvedScope?.reused_phases ?? []).map(r => (typeof r === 'string' ? r : r?.phase)).filter(Boolean),
      requested_phases: candReqPhases,
      completion_phases: resolvedScope ? executionCompletionPhases(resolvedScope) : [],
      requested_results: Array.isArray(resolvedScope?.requested_results) ? [...resolvedScope.requested_results] : candReqResults,
      completion_target: resolvedScope?.completion_target ?? candTarget,
      requirement_path: reqPath, mismatch_reasons: mismatchReasons,
    };
  } catch (e) {
    const msg = String(e?.message ?? e);
    return { ...empty, ...failure('invalid', e), owner_request_mismatch: hasExplicit, owner_mismatch_reasons: hasExplicit ? [msg] : [], mismatch_reasons: [msg] };
  }
}

/** 蓝图的活动施工单位：原生枚举，去掉被精确取代而退役的；目录取原生身份给出的位置。 */
function activeUnits(native, projectRoot, blueprintId, reportPhases) {
  const retired = native.module('scripts/utils/component-closure-inputs.ts').retiredChangeUnitIds(native.root, blueprintId);
  const encode = native.module('scripts/utils/feature-identity.js').encodeCuFeatureId;
  return native.module('scripts/utils/change-unit-path.ts').enumerateCanonicalChangeUnits(native.root, blueprintId)
    .map(u => String(u.changeUnit.change_unit_id)).filter(id => !retired.has(id)).sort()
    .map(id => {
      const featureId = encode(blueprintId, id);
      const dir = featureDir(projectRoot, featureId);
      return { change_unit_id: id, feature_id: featureId, path: dir ? rel(native.root, dir) : null,
        ...(reportPhases ? { phase_reports: reportPhases.map(phase => ({ phase, ...phaseReportsDir(projectRoot, featureId, phase) })) } : {}) };
    });
}

/** 蓝图旁的原生评审投影：没有、与这一版 canonical 的确定性派生对不上（stale）、有效。 */
function readProjection(native, checked, blueprintId) {
  const file = path.join(path.dirname(checked.canonicalPath), 'component-blueprint.review.md');
  const out = { path: rel(native.root, file) };
  if (!fs.existsSync(file)) return { ...out, status: 'missing', issues: [] };
  const issues = native.module('scripts/utils/blueprint-host-seams.ts')
    .validateBlueprintReviewPublication(fs.readFileSync(file, 'utf8'), native.root, String(blueprintId));
  return { ...out, status: issues.length ? 'stale' : 'valid', issues };
}

/**
 * 核一份来源物化（requirement-source-materialization@1 形状）：走 Maison 公开前蓝图 CLI
 * `check-component-blueprint.ts --materialization <临时文件> --json` 校验信封、项目内 source_ref、
 * 原始字节摘要、provenance 与 authority；坏信封止于发布前，不写入需求的 `blueprint/`。
 */
function checkSources(projectRoot, doc) {
  const absRoot = path.resolve(projectRoot);
  const harness = path.join(absRoot, 'framework', 'harness');
  const script = path.join(harness, 'scripts', 'check-component-blueprint.ts');
  const reg = path.join(harness, 'node_modules', 'ts-node', 'register', 'transpile-only');
  if (!fs.existsSync(script) || !fs.existsSync(path.join(harness, 'node_modules', 'ts-node'))) {
    throw new Error(`找不到目标工程的 framework/harness/scripts/check-component-blueprint.ts 或 ts-node 依赖（${absRoot}）`);
  }
  const tmpDir = fs.mkdtempSync(path.join(os.tmpdir(), 'devops-materialization-'));
  const tmpFile = path.join(tmpDir, 'requirement-source-materialization.json');
  try {
    fs.writeFileSync(tmpFile, JSON.stringify(doc ?? null, null, 2), 'utf8');
    const bp = typeof doc?.blueprint_id === 'string' && doc.blueprint_id.trim() ? doc.blueprint_id.trim() : '__missing__';
    const proc = spawnSync(
      process.execPath,
      ['-r', reg, script, '--project-root', absRoot, '--blueprint', bp, '--materialization', tmpFile, '--json'],
      { cwd: harness, encoding: 'utf8', maxBuffer: 16 * 1024 * 1024 },
    );
    if (proc.error) throw new Error(`执行原生 check-component-blueprint --materialization 失败：${proc.error.message}`);
    const out = String(proc.stdout ?? '').trim();
    const start = out.indexOf('{');
    if (start < 0) {
      throw new Error(`原生 check-component-blueprint --materialization 未返回 JSON（退出 ${proc.status}）：${(proc.stderr || out).trim()}`);
    }
    const parsed = JSON.parse(out.slice(start));
    const issues = Array.isArray(parsed.issues) ? parsed.issues : [];
    return { status: parsed.status === 'PASS' && !issues.length ? 'ok' : 'invalid', issues };
  } finally {
    fs.rmSync(tmpDir, { recursive: true, force: true });
  }
}

/**
 * 首次反馈的质询候选：**读候选只有这一处**。验证它属于本需求、本轮目录与候选字节 SHA 对应，
 * 同目录 `task.md` 与独立 `reply.md` 都可读且有内容；用 harness 的同一 YAML 解析器取蓝图、组件与 revision。
 * 候选只定位被评原件，不承担同意；目标/版本是否仍是当前由原生校验判。
 */
function readQuestioningCandidate(projectRoot, blueprintId, declared) {
  const root = path.resolve(projectRoot);
  const problems = [];
  const rel = String(declared ?? '').trim().split('\\').join('/');
  if (!rel) {
    return { problems: ['首次反馈要带质询任务第 7 块给的工程相对 candidate.yaml 路径'], info: null };
  }
  if (path.isAbsolute(rel) || rel.split('/').includes('..')) {
    return { problems: [`质询候选「${rel}」不是工程内的相对路径：按第 7 块给的位置写，不写盘上别的目录`], info: null };
  }
  let featuresDir = 'doc/features';
  try {
    featuresDir = JSON.parse(fs.readFileSync(path.join(root, 'framework.config.json'), 'utf-8'))?.paths?.features_dir ?? featuresDir;
  } catch { /* 配置读不出时按约定目录；路径对不上会在下面报 */ }
  const base = [featuresDir, blueprintId, 'blueprint', 'questioning'].join('/');
  const folder = rel.slice(0, rel.lastIndexOf('/'));
  const name = rel.slice(rel.lastIndexOf('/') + 1);
  if (!rel.startsWith(`${base}/`) || name !== 'candidate.yaml' || folder.split('/').length !== base.split('/').length + 1) {
    return { problems: [`质询候选「${rel}」不是本需求 ${blueprintId} 的 \`${base}/<候选字节 sha16>/candidate.yaml\`：`
      + '按质询任务第 7 块给的位置补取'], info: null };
  }
  const round = folder.slice(folder.lastIndexOf('/') + 1);
  const abs = path.join(root, ...rel.split('/'));
  let bytes;
  try { bytes = fs.readFileSync(abs); } catch (e) {
    return { problems: [`质询候选 ${rel} 读不到（${e?.code ?? e?.message ?? e}）：从第 7 块所指的那次质询补取 candidate.yaml`], info: null };
  }
  const sha = crypto.createHash('sha256').update(bytes).digest('hex');
  if (round !== sha.slice(0, 16)) {
    problems.push(`质询候选目录 ${round} 与候选字节摘要 ${sha.slice(0, 16)} 对不上：不是原生留下的那一份，按第 7 块补取`);
  }
  let candidate;
  try {
    candidate = parseYaml(bytes.toString('utf-8'));
  } catch (e) {
    problems.push(`质询候选 ${rel} 不是可解析的 YAML（${String(e?.message ?? e).split(/\r?\n/)[0]}）：按第 7 块的候选原件补取`);
    candidate = null;
  }
  const task = path.join(path.dirname(abs), 'task.md');
  const reply = path.join(path.dirname(abs), 'reply.md');
  let replySha = null;
  for (const [label, file] of [['任务 task.md', task], ['独立回复 reply.md', reply]]) {
    let raw = null;
    try { raw = fs.readFileSync(file); } catch { raw = null; }
    if (raw === null || !raw.toString('utf-8').trim()) {
      problems.push(`质询候选同目录缺可读的${label}（${path.relative(root, file).split(path.sep).join('/')}）：`
        + '这一轮还没有可核的质询原件，按第 7 块补齐后再交反馈');
    } else if (file === reply) {
      replySha = crypto.createHash('sha256').update(raw).digest('hex');
    }
  }
  if (candidate && typeof candidate !== 'object') {
    problems.push(`质询候选 ${rel} 的内容不是对象：按原生质询候选原件补取`);
    candidate = null;
  }
  if (candidate) {
    if (String(candidate.blueprint_id ?? '') !== String(blueprintId)) {
      problems.push(`质询候选的蓝图「${String(candidate.blueprint_id)}」不是本需求 ${blueprintId}：换成本需求的同轮候选`);
    }
    if (!String(candidate.component_id ?? '').trim() || Number.isNaN(Number(candidate.revision))) {
      problems.push(`质询候选 ${rel} 缺 component_id 或 revision：按原生质询候选原件补取`);
    }
  }
  const info = {
    round, candidate: rel, candidate_sha256: sha,
    task: path.relative(root, task).split(path.sep).join('/'),
    reply: path.relative(root, reply).split(path.sep).join('/'),
    reply_sha256: replySha,
    revision: candidate && !Number.isNaN(Number(candidate.revision)) ? Number(candidate.revision) : null,
    blueprint_id: candidate ? String(candidate.blueprint_id ?? '') : null,
    component_id: candidate ? String(candidate.component_id ?? '') : null,
  };
  return { problems, info };
}

/**
 * 核一份设计评审反馈（blueprint-review-feedback@1）的候选资格：原生只判每条够不够格进入调和（授权、证据、版本、目标地址），
 * 不判接受与否，也不说处理了没有。
 * `questioningCandidate` 给了时按这一份质询候选绑定首次反馈：读候选只此一处，候选与任务/回复不齐或身份不符即不具备资格。
 */
export function checkFeedback(projectRoot, blueprintId, doc, questioningCandidate = null) {
  const native = loadNative(projectRoot);
  const candidate = questioningCandidate ? readQuestioningCandidate(projectRoot, blueprintId, questioningCandidate) : { problems: [], info: null };
  if (candidate.problems.length) {
    return { status: 'invalid', issues: candidate.problems.map(message => ({ code: 'questioning_candidate_invalid', message })),
      candidates: null, ...(candidate.info ? { questioning: candidate.info } : {}) };
  }
  const read = readBlueprint(projectRoot, blueprintId, 'draft');
  if (read.status !== 'ok') return { status: read.status, issues: read.issues ?? [], candidates: null, ...(candidate.info ? { questioning: candidate.info } : {}) };
  const issues = [];
  if (candidate.info) {
    if (candidate.info.revision !== Number(doc?.source_revision)) {
      issues.push({ code: 'review_feedback_source_revision_not_questioned',
        message: `反馈的 source_revision=${String(doc?.source_revision)} 不是本次质询候选的 revision=${String(candidate.info.revision)}：`
          + '首次反馈评的是质询当时那一版，不能把旧稿意见改成当前版本号' });
    }
    if (candidate.info.component_id && candidate.info.component_id !== String(read.blueprint.component_id)) {
      issues.push({ code: 'questioning_candidate_component_mismatch',
        message: `质询候选的组件「${candidate.info.component_id}」与当前蓝图组件「${String(read.blueprint.component_id)}」不一致` });
    }
  }
  const intake = native.module('scripts/utils/blueprint-host-seams.ts').validateBlueprintReviewFeedback(doc, read.blueprint);
  issues.push(...intake.issues);
  return {
    status: issues.some(i => i.severity === 'BLOCKER') || issues.some(i => ['questioning_candidate_invalid',
      'review_feedback_source_revision_not_questioned', 'questioning_candidate_component_mismatch'].includes(i.code)) ? 'invalid' : 'ok',
    issues,
    candidates: { rulings: intake.authoritativeRulingCandidateIds, facts: intake.factSupplementCandidateIds },
    revision: read.blueprint.revision,
    ...(candidate.info ? { questioning: candidate.info } : {}),
  };
}

/**
 * 当前蓝图里与某份反馈精确相关的决定：来源 `provenance.source_ref` 恰好是「反馈文件的工程相对路径#feedback_id」的那些，
 * 带原生 status 与当前 revision。只是观察：有相关决定不等于反馈被接受，是否接受看负责方的实际回复与当前设计。
 */
export function feedbackRelated(projectRoot, blueprintId, ref, ids) {
  const read = readBlueprint(projectRoot, blueprintId, 'draft');
  if (read.status !== 'ok') return { status: read.status, issues: read.issues ?? [], related: {} };
  const related = Object.fromEntries(ids.map(id => [id, (read.blueprint.decisions_and_gaps?.decisions ?? [])
    .filter(d => d?.provenance?.source_ref === `${ref}#${id}`)
    .map(d => ({ decision_id: d.decision_id, status: d.status }))]));
  return { status: 'ok', issues: [], revision: read.blueprint.revision, related };
}

/** 需求正文要调用方给：原生恢复不出，或给的与冻结绑定对不上。 */
const requirementGap = message => Object.assign(new Error(message), { code: 'requirement_text_needed' });

/**
 * 无 run 的 spec 按原生阶段调用恢复并核对原始需求：冻结候选的需求绑定指向来源文件时按原路径读回，
 * inline 或旧候选没存正文时用调用方给的原文；两种都按冻结绑定核一遍，来源变了照原生报 stale。
 */
function resolveIdentityParts(native, feature) {
  const identity = native.module('scripts/utils/feature-identity.js');
  const { loadFrameworkConfig } = native.module('config.ts');
  const kind = identity.classifyFeatureId(feature);
  const relPath = identity.featureRelativePath(feature);
  const featuresDir = loadFrameworkConfig(native.root).paths?.features_dir ?? 'doc/features';
  const dir = path.join(native.root, ...featuresDir.split('/'), ...String(relPath).split('/'));
  return { kind, relPath, featuresDir, dir };
}

function bindingDepFiles(native, binding, { resolveRel = false } = {}) {
  if (!binding || !Array.isArray(binding.dependencies)) return [];
  const { inferLegacyProjectRoot, resolveDependencyPath } = native.module('scripts/utils/project-relative-path.ts');
  const legacyRoot = inferLegacyProjectRoot(native.root, binding);
  return binding.dependencies
    .filter(dep => dep?.path && dep.exists !== false)
    .map(dep => {
      try {
        const abs = resolveDependencyPath(native.root, dep.path, legacyRoot);
        if (!fs.existsSync(abs) || !fs.statSync(abs).isFile()) return null;
        return resolveRel ? rel(native.root, abs) : abs;
      } catch { return null; }
    })
    .filter(Boolean);
}

/**
 * 无 run 的 spec 按原生恢复原始需求正文：范围里已经绑定唯一存在文件就直接读，
 * inline 或旧候选没存正文时用调用方给的原文；两种都按冻结绑定核一遍，来源变了照原生报 stale。
 */
function runlessRequirement(native, feature, supplied) {
  const { featureRequirementBinding } = native.module('scripts/utils/feature-track.ts');
  const { inferLegacyProjectRoot } = native.module('scripts/utils/project-relative-path.ts');
  const { resolveRequirementInput } = native.module('scripts/utils/goal-manifest.ts');
  const { readBoundInput } = native.module('scripts/utils/capability-resolution.ts');
  const binding = featureRequirementBinding(native.root, feature);
  const legacyRoot = inferLegacyProjectRoot(native.root, binding);
  let requirement;
  if (supplied.requirement !== undefined || supplied.requirementFile !== undefined) {
    requirement = resolveRequirementInput({ requirement: supplied.requirement, requirementFile: supplied.requirementFile, projectRoot: native.root });
  } else {
    const sources = bindingDepFiles(native, binding);
    if (sources.length !== 1) throw requirementGap('范围候选没有保存可恢复的需求来源文件（inline 或旧候选）：调用方用 --requirement-file 或 --requirement 给出原始需求正文');
    requirement = resolveRequirementInput({ requirementFile: sources[0], projectRoot: native.root });
  }
  if (!requirement.text?.trim()) throw requirementGap('spec 阶段缺少原始需求正文');
  try {
    readBoundInput({
      frameworkRoot: native.frameworkRoot, projectRoot: native.root, feature, phase: 'spec', track: 'full',
      requirement: requirement.text, requirementSourceFiles: binding.dependencies.length ? requirement.sources : [],
      inputContext: { schema_version: '1.1', subject: { feature }, obligations: {}, required_outputs: [] },
    }, binding, legacyRoot);
  } catch (e) {
    throw Object.assign(e, { code: 'requirement_stale' });
  }
  return { requirement: requirement.text, requirementSourceFiles: requirement.sources };
}

/**
 * 原生 Feature 的身份与目录：CU 在 `<蓝图>/<施工单位>/`，平铺维护 Feature 在它自己的目录；CU 另带设计引用。
 * 阶段钩子按它找本阶段产物，不按需求名拼路径。
 *
 * @returns {{status: string, kind?: string, blueprintId?: string, changeUnitId?: string, dir?: string,
 *            design_refs?: object[], blueprint_ref?: object|null, issues: object[]}}
 */
export function featureIdentity(projectRoot, feature) {
  const native = loadNative(projectRoot);
  let parts;
  try {
    parts = resolveIdentityParts(native, feature);
  } catch (e) {
    return failure('invalid', e);
  }
  const out = { status: 'ok', ...parts.kind, dir: parts.dir, design_refs: [], blueprint_ref: null, issues: [] };
  if (parts.kind.kind !== 'cu') return out;
  try {
    const unit = native.module('scripts/utils/change-unit-path.ts').loadCanonicalChangeUnit(native.root, parts.kind.blueprintId, parts.kind.changeUnitId).changeUnit;
    return { ...out, design_refs: unit.design_refs ?? [], blueprint_ref: unit.component_blueprint_ref };
  } catch (e) {
    return { ...out, ...failure('invalid', e) };
  }
}

/**
 * 逻辑 Feature 的原生身份、物理目录与（给了阶段时）各阶段报告目录：只复用 `featureIdentity` 与 `phaseReportsDir`，
 * 不进入阶段能力解析、不冻结范围，阶段还没开始时也取得到路径。
 */
function featureIdentityReport(projectRoot, feature, phases) {
  const id = featureIdentity(projectRoot, feature);
  const { dir, ...rest } = id;
  const native = loadNative(projectRoot);
  return { ...rest, dir: dir ? rel(native.root, dir) : null,
    ...(phases ? { phase_reports: phases.map(phase => {
      const r = phaseReportsDir(projectRoot, feature, phase);
      return { phase, ...(r.dir ? { dir: rel(native.root, r.dir) } : r) };
    }) } : {}) };
}

/**
 * 阶段证据当前有效性：原生 `recomputePhaseEvidenceStaleness` 的逐阶段结论原样返回（verdict、changed_paths、
 * integrity_errors、propagated_from）。不传 run 与 pending owner，不自建失效账本。
 */
function resolveEffectiveRunId(explicitRunId) {
  const explicit = String(explicitRunId ?? '').trim();
  const envRun = String(process.env.MAISON_GOAL_RUN_ID ?? '').trim();
  if (explicit && envRun && explicit !== envRun) {
    throw Object.assign(
      new Error(`显式传入的 goalRunId（${explicit}）与宿主注入的 MAISON_GOAL_RUN_ID（${envRun}）冲突`),
      { code: 'run_id_conflict' },
    );
  }
  return explicit || envRun || undefined;
}

export function phaseEvidence(projectRoot, feature, chain, { goalRunId = undefined } = {}) {
  const native = loadNative(projectRoot);
  try {
    const runId = resolveEffectiveRunId(goalRunId);
    const results = native.module('scripts/utils/phase-evidence-manifest.ts')
      .recomputePhaseEvidenceStaleness(native.root, feature, chain, {
        frameworkRoot: native.frameworkRoot,
        ...(runId ? { runId } : {}),
      });
    return { status: 'ok', results, issues: [] };
  } catch (e) {
    return failure('invalid', e);
  }
}

/**
 * Feature 此刻的当前处置（只读）：通过 `resolveEffectiveScopeSource` 解析生效作用域与 run_id 后调用原生
 * `readCurrentDispositionInput`，保证 request-only / frozen 范围按实际端点与 scope 检查处置，不写任何文件，不吞归属错误。
 */
export function currentDisposition(projectRoot, feature, chain, { goalRunId = undefined } = {}) {
  const native = loadNative(projectRoot);
  try {
    const runId = resolveEffectiveRunId(goalRunId);
    const resolvedScope = native.module('scripts/utils/goal-run-creation.ts')
      .resolveEffectiveScopeSource(native.root, feature, runId);
    if (runId && !resolvedScope) {
      return failure('invalid', Object.assign(new Error(`run ${runId} 缺少已冻结出生范围，无法读取处置`), { code: 'run_scope_missing' }));
    }
    const effectiveRunId = resolvedScope?.run_id || runId;
    const input = native.module('scripts/utils/verify-feature-completion.ts')
      .readCurrentDispositionInput({
        projectRoot: native.root,
        frameworkRoot: native.frameworkRoot,
        feature,
        chain,
        ...(resolvedScope?.scope ? { executionScope: resolvedScope.scope } : {}),
        ...(effectiveRunId ? { runId: effectiveRunId } : {}),
      });
    const got = native.module('scripts/utils/check-disposition.ts').resolveCurrentDisposition(input);
    const row = x => ({ phase: x.phase, id: x.id, action: x.action, affects: x.affects, severity: x.severity,
      owner: x.owner ?? x.phase, detail: x.detail });
    return { status: 'ok', feature, chain, completion_eligible: got.completionEligible, release_ready: got.releaseReady,
      completion_blocking: got.completionBlocking.map(row), release_blocking: got.releaseBlocking.map(row),
      disclosed: got.disclosed.map(row), reasons: got.reasons, issues: [] };
  } catch (e) {
    return failure('invalid', e);
  }
}

/**
 * 只读读取单阶段当前实际产物/审查状态与已配置 adapter，供 `next`/`dispatch` 决定精确下一步公开命令行。
 * 正式阶段闭环判定已收口到 `readPhaseClosure`，此处不再输出旧 `closure_committed`。
 */
export function phaseActionState(projectRoot, feature, phase) {
  const native = loadNative(projectRoot);
  let adapter = null;
  try {
    const localCfg = native.module('scripts/utils/framework-local-config.ts').loadLocalConfig(native.root);
    const fwCfg = native.module('config.ts').loadFrameworkConfig(native.root);
    adapter = localCfg?.agent_adapter ?? fwCfg?.agent_adapter ?? null;
  } catch { adapter = null; }
  const dir = phaseReportsDir(projectRoot, feature, phase);
  if (dir.error) {
    return { summary_verdict: null, has_verifier_request: false, verifier_ok: false, verifier_verdict: null, adapter };
  }
  let summary = null;
  try {
    summary = JSON.parse(fs.readFileSync(path.join(dir.dir, 'summary.json'), 'utf8'));
  } catch { summary = null; }
  let verifierOk = false;
  let verifierVerdict = null;
  if (summary?.verifier_subject_id) {
    try {
      const ev = native.module('scripts/utils/verifier-evidence.ts')
        .loadVerifierEvidenceForSubject(native.root, feature, phase, summary.verifier_subject_id, { frameworkRoot: native.frameworkRoot });
      verifierOk = Boolean(ev?.ok);
      verifierVerdict = ev?.ok ? (ev.evidence?.verdict ?? null) : null;
    } catch { verifierOk = false; }
  }
  const hasRequest = Boolean(summary?.verifier_request || (summary?.verifier_subject_id
    && fs.existsSync(path.join(dir.dir, `verifier.request.${summary.verifier_subject_id}.json`))));
  return {
    summary_verdict: summary?.verdict ?? null,
    has_verifier_request: hasRequest,
    verifier_ok: verifierOk,
    verifier_verdict: verifierVerdict,
    adapter,
  };
}

function parseReceiptFrontmatter(native, raw) {
  const m = /^---\r?\n([\s\S]*?)\r?\n---(?:\r?\n|$)/.exec(String(raw ?? ''));
  if (!m) return null;
  try {
    return native.require('yaml').parse(m[1]) ?? null;
  } catch {
    return null;
  }
}

/**
 * 阶段正式证据与人读回执只读查询（B 组）：只消费原生 summary、manifest、freshness、verifier 与回执事实。
 */
function readPhaseClosure(projectRoot, feature, phase, { goalRunId = undefined, phaseProducer = null } = {}) {
  const native = loadNative(projectRoot);
  const mkReceipt = (status, pathRel, extra = {}) => ({
    status, path: pathRel, matches_closure: status === 'matched', legacy_protected: status === 'legacy_protected', mismatches: [], ...extra,
  });
  const emptyClosure = (extra) => ({
    status: 'invalid', feature, phase, owner: 'none', run_id: null, attempt_id: null, scope_fingerprint: null,
    summary_path: null, closure_fingerprint: null, committed_at: null, evidence_manifest_path: null,
    framework_version: null, receipt_path: null, receipt_status: null,
    receipt_check: mkReceipt('unverified', null, { reason: '' }),
    freshness: null, verifier: null, closed: false, issues: [], ...extra,
  });
  try {
    const hasExplicitProducerRun = Boolean(phaseProducer && Object.prototype.hasOwnProperty.call(phaseProducer, 'run_id'));
    const producerRunState = hasExplicitProducerRun
      ? (phaseProducer.run_id === null ? 'explicit_runless' : 'explicit_run')
      : (goalRunId ? 'explicit_run' : 'unknown');
    const reqRunId = producerRunState === 'explicit_runless'
      ? undefined
      : (hasExplicitProducerRun ? String(phaseProducer.run_id ?? '').trim() || undefined : resolveEffectiveRunId(goalRunId));
    const resolvedScope = native.module('scripts/utils/goal-run-creation.ts').resolveEffectiveScopeSource(native.root, feature, reqRunId);
    const owner = producerRunState === 'explicit_runless'
      ? (resolvedScope?.scope ? 'feature' : 'none')
      : (resolvedScope?.run_id ? 'run' : (resolvedScope?.scope ? 'feature' : 'none'));
    const runId = owner === 'run' ? (resolvedScope.run_id ?? reqRunId ?? null) : null;
    const scopeFp = resolvedScope?.scope ? native.module('scripts/utils/execution-scope.ts').executionScopeFingerprint(resolvedScope.scope) : null;

    const dir = phaseReportsDir(projectRoot, feature, phase);
    if (dir.error) return emptyClosure({ owner, run_id: runId, scope_fingerprint: scopeFp, receipt_check: mkReceipt('unverified', null, { reason: dir.error }), issues: [dir.error] });

    const { phaseEvidenceManifestPath, loadPhaseEvidenceManifest, recomputePhaseEvidenceStaleness } = native.module('scripts/utils/phase-evidence-manifest.ts');
    const summaryAbs = path.join(dir.dir, 'summary.json');
    const summaryRel = rel(native.root, summaryAbs);
    const canonicalManifestRel = rel(native.root, phaseEvidenceManifestPath(native.root, feature, phase));
    const canonicalReceiptAbs = native.module('config.ts').resolveReceiptFilePath(native.root, feature, phase).path;
    const canonicalReceiptRel = rel(native.root, canonicalReceiptAbs);

    const issues = [];
    let summary = null, summarySha = null;
    if (!fs.existsSync(summaryAbs)) issues.push(`${phase} 缺少 canonical summary.json（${summaryRel}）`);
    else {
      try {
        const bytes = fs.readFileSync(summaryAbs);
        summarySha = crypto.createHash('sha256').update(bytes).digest('hex');
        summary = JSON.parse(bytes.toString('utf8'));
      } catch (e) { issues.push(`${phase} summary.json 解析失败：${String(e?.message ?? e)}`); }
    }

    const verifiedAttemptId = owner === 'run' ? (String(phaseProducer?.attempt ?? summary?.closure_commit?.attempt_id ?? summary?.attempt_id ?? '').trim() || null) : null;
    const summaryOk = Boolean(summary && summary.verdict === 'PASS' && summary.closure_status === 'closed' && summary.closure_commit?.schema_version === '1.0');
    if (summary && !summaryOk) {
      if (summary.verdict !== 'PASS') issues.push(`${phase} summary verdict=${String(summary.verdict ?? '缺失')}（须 PASS）`);
      if (summary.closure_status !== 'closed') issues.push(`${phase} summary closure_status=${String(summary.closure_status ?? 'open')}（未闭环）`);
      if (summary.closure_commit?.schema_version !== '1.0') issues.push(`${phase} summary closure_commit.schema_version=${String(summary.closure_commit?.schema_version ?? '缺失')}（须 1.0）`);
    }
    const commitManifestRel = summary?.closure_commit?.evidence_manifest_path ? String(summary.closure_commit.evidence_manifest_path).replace(/\\/g, '/') : null;
    const manifestPathMatches = Boolean(commitManifestRel && commitManifestRel === canonicalManifestRel);
    if (summaryOk && !manifestPathMatches) issues.push(`${phase} closure_commit.evidence_manifest_path（${commitManifestRel ?? '缺失'}）与规范路径（${canonicalManifestRel}）不一致`);

    const loadedManifest = loadPhaseEvidenceManifest(native.root, feature, phase);
    const manifestIntegrityOk = Boolean(loadedManifest?.integrityOk && loadedManifest.manifest?.feature === feature && loadedManifest.manifest?.phase === phase);
    if (!loadedManifest) issues.push(`${phase} 缺少阶段物证清单（${canonicalManifestRel}）`);
    else if (!manifestIntegrityOk) issues.push(`${phase} 阶段物证清单完整性或对象归属校验失败`);
    const summaryBound = Boolean(manifestIntegrityOk && summarySha && (loadedManifest.manifest?.outputs ?? []).some(o => o?.path === summaryRel && o?.exists === true && o?.sha256 === summarySha));
    if (manifestIntegrityOk && summarySha && !summaryBound) issues.push(`${phase} 阶段物证清单 outputs 未精确绑定当前 summary.json（${summaryRel}）及其原字节 SHA-256`);

    const freshness = recomputePhaseEvidenceStaleness(native.root, feature, [phase], { frameworkRoot: native.frameworkRoot, ...(runId ? { runId } : {}) })?.[0] ?? null;
    const freshnessOk = freshness?.verdict === 'fresh';
    if (!freshnessOk) {
      const changed = freshness?.changed_paths?.length ? `（变更：${freshness.changed_paths.slice(0, 5).join('、')}）` : '';
      issues.push(`${phase} 阶段证据未保鲜（verdict=${freshness?.verdict ?? 'unknown'}）${changed}`);
    }

    const subjectId = summary?.verifier_subject_id || summary?.verifier_closure?.reviewed_subject_id || null;
    const hasReq = Boolean(summary?.verifier_request || (subjectId && fs.existsSync(path.join(dir.dir, `verifier.request.${subjectId}.json`))));
    let verifier = { required: Boolean(subjectId || hasReq), subject_id: subjectId, ok: !subjectId && !hasReq, verdict: null, report_path: null, blocker_count: null };
    if (subjectId) {
      try {
        const ev = native.module('scripts/utils/verifier-evidence.ts').loadVerifierEvidenceForSubject(native.root, feature, phase, subjectId, { frameworkRoot: native.frameworkRoot });
        const vVerdict = ev?.ok ? (ev.evidence?.verdict ?? null) : null;
        const vOk = Boolean(ev?.ok && ['PASS', 'PASS_WITH_DEGRADATION'].includes(vVerdict));
        verifier = { required: true, subject_id: subjectId, ok: vOk, verdict: vVerdict, report_path: ev?.ok ? (ev.evidence?.md_path_rel ?? null) : null, blocker_count: ev?.ok ? (ev.evidence?.blocker_count ?? null) : null };
        if (!vOk) issues.push(`${phase} 独立审查证据无效或未通过（subject=${subjectId}，verdict=${vVerdict ?? 'missing'}）`);
      } catch (e) {
        verifier = { required: true, subject_id: subjectId, ok: false, verdict: null, report_path: null, blocker_count: null };
        issues.push(`${phase} 独立审查证据读取失败：${String(e?.message ?? e)}`);
      }
    }

    const commitReceiptRel = summary?.closure_commit?.receipt_path ? String(summary.closure_commit.receipt_path).replace(/\\/g, '/') : null;
    let receiptCheck;
    if (!fs.existsSync(canonicalReceiptAbs)) {
      receiptCheck = mkReceipt('missing', canonicalReceiptRel, { reason: '缺少人读回执投影文件（原生已提交闭环及其时间继续有效，交有权者沿原路径补投，不重跑作者或验证）' });
    } else {
      const rawReceipt = fs.readFileSync(canonicalReceiptAbs, 'utf8');
      if (!/^receipt_schema:\s*"?2\.[01]"?/m.test(rawReceipt)) {
        receiptCheck = mkReceipt('legacy_protected', canonicalReceiptRel, { reason: '现有回执为旧格式，受固定版 Maison 保护不覆写（phase-closure-finalizer.ts），保留 S11 缺证提示' });
      } else {
        const fm = parseReceiptFrontmatter(native, rawReceipt);
        const expected = native.module('scripts/utils/receipt-scaffold.ts').collectReceiptProjectionFacts(native.root, feature, phase, { frameworkRoot: native.frameworkRoot, attemptId: verifiedAttemptId ?? '' });
        const mismatches = !fm || typeof fm !== 'object' ? ['回执 2.x 头 YAML 无法解析'] : [
          ...(commitReceiptRel && commitReceiptRel !== canonicalReceiptRel ? [`summary.closure_commit.receipt_path(${commitReceiptRel}) 与规范路径(${canonicalReceiptRel}) 不一致`] : []),
          ...(String(fm.feature ?? '') !== feature ? [`回执 feature(${String(fm.feature ?? '')}) 与当前对象(${feature}) 不符`] : []),
          ...(String(fm.phase ?? '') !== phase ? [`回执 phase(${String(fm.phase ?? '')}) 与当前阶段(${phase}) 不符`] : []),
          ...(owner === 'run' && verifiedAttemptId && String(fm.claimed_attempt_id ?? '') !== verifiedAttemptId ? [`回执 claimed_attempt_id(${String(fm.claimed_attempt_id ?? '')}) 与已证 attempt(${verifiedAttemptId}) 不符`] : []),
          ...(owner === 'feature' && String(fm.claimed_attempt_id ?? '').trim() !== '' ? [`独立 Feature 回执不应声明 claimed_attempt_id(${String(fm.claimed_attempt_id)})`] : []),
          ...(expected.verifier?.report_path && String(fm.verifier?.report_path ?? '') !== expected.verifier.report_path ? [`回执 verifier.report_path(${String(fm.verifier?.report_path ?? '')}) 与本次签发(${expected.verifier.report_path}) 不符`] : []),
          ...(expected.verifier?.report_path && String(fm.verifier?.verdict ?? '') !== expected.verifier.verdict ? [`回执 verifier.verdict(${String(fm.verifier?.verdict ?? '')}) 与本次裁决(${expected.verifier.verdict}) 不符`] : []),
        ];
        receiptCheck = mismatches.length === 0 ? mkReceipt('matched', canonicalReceiptRel) : mkReceipt('mismatch', canonicalReceiptRel, { mismatches, reason: mismatches.join('；') });
      }
    }

    return {
      status: 'ok', feature, phase, owner, producer_run_state: producerRunState, run_id: runId, attempt_id: verifiedAttemptId, scope_fingerprint: scopeFp,
      summary_path: summaryRel, closure_fingerprint: summaryOk ? summarySha : null,
      committed_at: summaryOk ? (summary.closure_commit?.committed_at ?? null) : null,
      evidence_manifest_path: commitManifestRel || canonicalManifestRel,
      framework_version: summary?.framework_version ?? loadedManifest?.manifest?.environment?.framework_version ?? null,
      receipt_path: commitReceiptRel || canonicalReceiptRel, receipt_status: summary?.receipt_status ?? null,
      receipt_check: receiptCheck,
      freshness: freshness ? { verdict: freshness.verdict, changed_paths: freshness.changed_paths ?? [], integrity_errors: freshness.integrity_errors ?? [], propagated_from: freshness.propagated_from ?? null } : null,
      verifier, closed: Boolean(summaryOk && manifestPathMatches && summaryBound && freshnessOk && verifier.ok), issues,
    };
  } catch (e) {
    return emptyClosure({ ...failure('invalid', e), receipt_check: mkReceipt('unverified', null, { reason: String(e?.message ?? e) }), issues: [String(e?.message ?? e)] });
  }
}

const EXPLICIT_PATH_ROOT_RE = /^(?:doc\/|\.\.?\/|spec\/|plan\/|coding\/|review\/|ut\/|testing\/|AR\/|blueprint\/)\S+$/i;

/**
 * 逐件核验 CU 实际交付实物与对应阶段正式证据（R8）：
 * 按原生产物清单与明确项目路径精确匹配文件；其余未登记的自然语言或无结构绑定短语统一归入 unclassified_results，
 * 交原主会话按原请求意图核对，脚本不凭后缀猜测或代签达成。
 */
export function verifyCuDeliverables(projectRoot, feature, {
  goalRunId = undefined, requestedResults = [], completionTarget = null,
  phaseChain = [], reusedPhases = [], requiredOutputsByPhase = undefined, phaseProducers = {},
} = {}) {
  const native = loadNative(projectRoot);
  const idInfo = featureIdentity(projectRoot, feature);
  const featureRel = idInfo?.dir ? rel(native.root, idInfo.dir) : null;
  const { loadFeatureContracts, phaseContractIndex, loadArtifactInventory } = native.module('scripts/utils/skill-contract.ts');
  const { loadPhaseEvidenceManifest, evidenceEntryMatchesCurrentFile } = native.module('scripts/utils/phase-evidence-manifest.ts');
  const cfg = native.module('config.ts');

  const pIndex = phaseContractIndex(loadFeatureContracts(native.frameworkRoot));
  const phaseByArtifact = new Map();
  for (const [ph, entry] of pIndex.entries()) {
    for (const prod of entry?.phase?.produces ?? []) if (prod?.artifact) phaseByArtifact.set(prod.artifact, ph);
  }
  const byInvPath = new Map(), byBase = new Map();
  for (const art of loadArtifactInventory(native.frameworkRoot).artifacts ?? []) {
    const ownerPhase = phaseByArtifact.get(art.id) ?? null;
    for (const invPath of art.paths ?? []) {
      const rec = { artifactId: art.id, invPath, ownerPhase };
      byInvPath.set(invPath, rec);
      const base = path.posix.basename(invPath);
      byBase.set(base, [...(byBase.get(base) ?? []), rec]);
    }
  }
  const receiptByPath = new Map();
  for (const ph of pIndex.keys()) {
    try {
      const rp = rel(native.root, cfg.resolveReceiptFilePath(native.root, feature, ph).path);
      receiptByPath.set(rp, ph);
      if (featureRel && rp.startsWith(`${featureRel}/`)) receiptByPath.set(rp.slice(featureRel.length + 1), ph);
    } catch {}
  }

  const closureCache = new Map(), manifestCache = new Map();
  const getClosure = (ph) => {
    if (!closureCache.has(ph)) {
      const prod = phaseProducers?.[ph] ?? null;
      const hasProdRun = Boolean(prod && Object.prototype.hasOwnProperty.call(prod, 'run_id'));
      const effRun = hasProdRun ? prod.run_id : goalRunId;
      closureCache.set(ph, readPhaseClosure(projectRoot, feature, ph, { goalRunId: effRun ?? undefined, phaseProducer: prod }));
    }
    return closureCache.get(ph);
  };
  const getManifest = (ph) => (manifestCache.has(ph) ? manifestCache.get(ph) : (manifestCache.set(ph, loadPhaseEvidenceManifest(native.root, feature, ph)), manifestCache.get(ph)));

  const targets = [], seenInv = new Set(), businessResults = [], unclassifiedResults = [], deficits = [], openable = [], verifiedArtifacts = [];
  const addTarget = (rec, request, explicit) => { if (!seenInv.has(rec.invPath)) { seenInv.add(rec.invPath); targets.push({ ...rec, request, explicit }); } };
  const pushDeficit = (request, p, ph, reason) => deficits.push({
    request, path: p, phase: ph, owner: ph || 'design', reason,
  });

  const classifyRequestItem = (raw, explicit) => {
    const token = String(raw ?? '').trim().replace(/\\/g, '/');
    if (!token) return;
    if (byInvPath.has(token)) { addTarget(byInvPath.get(token), raw, explicit); return; }
    if (featureRel && token.startsWith(`${featureRel}/`)) {
      const sub = token.slice(featureRel.length + 1);
      if (byInvPath.has(sub)) { addTarget(byInvPath.get(sub), raw, explicit); return; }
    }
    if (receiptByPath.has(token)) {
      const ph = receiptByPath.get(token), cl = getClosure(ph);
      if (cl.receipt_check?.matches_closure && cl.closed) {
        if (!openable.includes(cl.receipt_check.path)) openable.push(cl.receipt_check.path);
        verifiedArtifacts.push({ request: raw, path: cl.receipt_check.path, artifact_id: 'phase-receipt', phase: ph, sha256: null, closure_fingerprint: cl.closure_fingerprint, committed_at: cl.committed_at });
      } else {
        pushDeficit(raw, cl.receipt_check?.path ?? token, ph, cl.receipt_check?.reason || `${ph} 人读回执未就绪或与已核闭环不符`);
      }
      return;
    }
    const baseHits = byBase.get(token) ?? [];
    if (baseHits.length === 1) { addTarget(baseHits[0], raw, explicit); return; }
    if (baseHits.length > 1) { pushDeficit(raw, token, null, `点名文件「${token}」存在歧义，匹配多份登记产物：${baseHits.map(h => h.invPath).join('、')}`); return; }
    if (EXPLICIT_PATH_ROOT_RE.test(token)) {
      pushDeficit(raw, token, null, `点名路径「${token}」未在当前 Feature（${featureRel ?? feature}）原生产物清单登记或指向其他对象`);
      return;
    }
    businessResults.push(raw);
    unclassifiedResults.push({ request: raw, reason: '未匹配原生产物清单，交原主会话按原请求意图核对，脚本不从文本形态代签达成或拒收' });
  };

  for (const r of Array.isArray(requestedResults) ? requestedResults : []) classifyRequestItem(r, true);
  const reusedList = (Array.isArray(reusedPhases) ? reusedPhases : []).map(r => (typeof r === 'string' ? r : r?.phase)).filter(Boolean);
  const allPhases = [...new Set([...(Array.isArray(phaseChain) ? phaseChain : []), ...reusedList])];
  for (const ph of allPhases) {
    if (requiredOutputsByPhase && Object.prototype.hasOwnProperty.call(requiredOutputsByPhase, ph)) {
      const reqOuts = requiredOutputsByPhase[ph];
      if (reqOuts === null || reqOuts === undefined) {
        pushDeficit(`${ph}:required_outputs`, `${ph}/required_outputs`, ph, `${ph} 阶段必需产物清单（required_outputs）未取得（null），不得当作空要求跳过`);
      } else if (Array.isArray(reqOuts)) {
        for (const outName of reqOuts) classifyRequestItem(outName, false);
      }
    }
    getClosure(ph);
  }

  for (const t of targets) {
    const resolved = resolveFeatureArtifact(projectRoot, feature, t.invPath);
    const expectedRel = featureRel ? `${featureRel}/${t.invPath}` : resolved.relPath;
    const ownerPhase = t.ownerPhase;
    const closure = ownerPhase ? getClosure(ownerPhase) : null;
    if (!resolved?.relPath || resolved.relPath !== expectedRel) {
      pushDeficit(t.request, expectedRel, ownerPhase, `产物路径 ${resolved?.relPath ?? t.invPath} 不属于当前 Feature 规范位置 ${expectedRel}`);
      continue;
    }
    if (!resolved.exists) {
      pushDeficit(t.request, expectedRel, ownerPhase, `请求产物 ${expectedRel} 不存在于磁盘`);
      continue;
    }
    if (!closure || !closure.closed) {
      pushDeficit(t.request, expectedRel, ownerPhase, `产物 ${expectedRel} 所属 ${ownerPhase} 阶段尚未形成有效新鲜闭环：${(closure?.issues ?? ['无闭环信息']).join('；')}`);
      continue;
    }
    const loadedM = getManifest(ownerPhase);
    const outputs = Array.isArray(loadedM?.manifest?.outputs) ? loadedM.manifest.outputs : [];
    const inputs = Array.isArray(loadedM?.manifest?.inputs) ? loadedM.manifest.inputs : [];
    const matchedEntry = outputs.find(o => o?.path === expectedRel && o?.exists === true)
      ?? (t.artifactId === 'review-report@1' ? inputs.find(i => i?.path === expectedRel && i?.exists === true) : null);
    if (!matchedEntry) {
      pushDeficit(t.request, expectedRel, ownerPhase, `产物 ${expectedRel} 未在 ${ownerPhase} 阶段物证清单 outputs 中以精确项目相对规范路径登记`);
      continue;
    }
    if (!evidenceEntryMatchesCurrentFile(native.root, matchedEntry, feature)) {
      pushDeficit(t.request, expectedRel, ownerPhase, `产物 ${expectedRel} 当前文件内容与 ${ownerPhase} 阶段已签物证清单登记值不一致`);
      continue;
    }
    if (!openable.includes(expectedRel)) openable.push(expectedRel);
    verifiedArtifacts.push({
      request: t.request, path: expectedRel, artifact_id: t.artifactId, phase: ownerPhase,
      sha256: matchedEntry.sha256 ?? null, closure_fingerprint: closure.closure_fingerprint, committed_at: closure.committed_at,
    });
  }

  const phaseClosures = {}, pendingReceiptProjections = [];
  for (const [ph, cl] of closureCache.entries()) {
    phaseClosures[ph] = cl;
    if (cl.closed && cl.receipt_check && !cl.receipt_check.matches_closure) {
      pendingReceiptProjections.push({
        phase: ph, receipt_path: cl.receipt_check.path, status: cl.receipt_check.status,
        legacy_protected: Boolean(cl.receipt_check.legacy_protected),
        reason: cl.receipt_check.reason || '人读回执待补投或与已核闭环不符',
      });
    }
  }

  return {
    ok: deficits.length === 0, completion_target: completionTarget, openable_artifacts: openable,
    verified_artifacts: verifiedArtifacts, business_results: businessResults,
    ...(unclassifiedResults.length ? { unclassified_results: unclassifiedResults, needs_owner_intent_check: true } : {}),
    deficits,
    phase_closures: phaseClosures, pending_receipt_projections: pendingReceiptProjections,
    reused_phases: reusedList,
  };
}

/**
 * 组件级关闭只读判定（S06 §3）：无父运行且需组件级验收时复用原生 `check-component-closure.ts` 与 `component-closure-validator.ts`。
 * 缺或失鲜且可写时交有权主会话带 `--write` 写入；保原生已披露降级。
 */
export function checkComponentClosureReadOnly(projectRoot, blueprintId) {
  const native = loadNative(projectRoot);
  const writeCmd = `npx ts-node framework/harness/scripts/check-component-closure.ts --project-root . --blueprint ${blueprintId} --write --json`;
  const readCmd = `npx ts-node framework/harness/scripts/check-component-closure.ts --project-root . --blueprint ${blueprintId} --json`;
  const okVerdict = (v) => v === 'PASS' || v === 'PASS_WITH_DEGRADATION';
  const formatEval = (checked, ev, fallbackErr = null) => {
    const evBlockers = (ev?.issues ?? []).filter(i => i?.severity === 'BLOCKER');
    const canWrite = !evBlockers.length && okVerdict(ev?.closure?.verdict);
    const verdict = checked?.closure?.verdict ?? ev?.closure?.verdict ?? null;
    const issues = checked
      ? (canWrite ? (checked.issues ?? []) : (evBlockers.length ? ev.issues : (checked.issues ?? [])))
      : (canWrite ? [{ id: 'component_closure_missing', severity: 'INFO', path: '$', message: String(fallbackErr?.message ?? fallbackErr) }]
        : (ev?.issues ?? [{ id: 'component_closure_blocked', severity: 'BLOCKER', path: '$', message: String(fallbackErr?.message ?? fallbackErr) }]));
    return {
      status: canWrite ? 'needs_write' : 'blocked', verdict, degraded: (ev?.closure?.verdict ?? verdict) === 'PASS_WITH_DEGRADATION',
      canonical_path: checked ? rel(native.root, checked.canonicalPath) : null, artifact_sha256: checked?.artifactSha256 ?? null,
      component_id: checked?.closure?.component_id ?? ev?.closure?.component_id ?? null, blueprint_id: blueprintId,
      issues, writable: canWrite, read_command: readCmd, write_command: canWrite ? writeCmd : null,
    };
  };
  try {
    const { checkCanonicalComponentClosure } = native.module('scripts/check-component-closure.ts');
    const { evaluateComponentClosure } = native.module('scripts/utils/component-closure-validator.ts');
    try {
      const checked = checkCanonicalComponentClosure(native.root, blueprintId);
      const blockers = (checked.issues ?? []).filter(i => i?.severity === 'BLOCKER');
      if (!blockers.length && okVerdict(checked.closure?.verdict)) {
        return {
          status: 'closed', verdict: checked.closure.verdict, degraded: checked.closure.verdict === 'PASS_WITH_DEGRADATION',
          canonical_path: rel(native.root, checked.canonicalPath), artifact_sha256: checked.artifactSha256,
          component_id: checked.closure.component_id ?? null, blueprint_id: checked.closure.blueprint_id ?? blueprintId,
          issues: checked.issues ?? [], writable: false, read_command: readCmd, write_command: null,
        };
      }
      return formatEval(checked, evaluateComponentClosure(native.root, blueprintId));
    } catch (missingErr) {
      return formatEval(null, evaluateComponentClosure(native.root, blueprintId), missingErr);
    }
  } catch (e) {
    return {
      status: 'blocked', verdict: null, degraded: false, canonical_path: null, artifact_sha256: null,
      component_id: null, blueprint_id: blueprintId,
      issues: [{ id: 'component_closure_check_failed', severity: 'BLOCKER', path: '$', message: String(e?.message ?? e) }],
      writable: false, read_command: readCmd, write_command: null,
    };
  }
}

/**
 * 独立 Story 审查的视觉裁定：取与需求同根的蓝图（标识就是需求标识）与它采用的本需求来源，按原生纯函数算看图能力与保真路由。
 *
 * - 需求原文取采用版本里的阅读正文（`text`、会议阅读件 `evidence`，图片与二进制原件不算）与必读人答（`answer`），Story、写作设计不进；
 *   取不到时说明来源不足，不拿作者摘要补。
 * - 执行身份是 `story:<需求>:<蓝图>:<revision>:<artifact_sha256>`，需求摘要用采用来源的身份 `sourcesIdentity`；
 *   能力取原生当前 adapter 的图像输入解析与 profile 的 OCR 就绪，审查者与作者同一执行能力（`reviewVision = hasVision`）。
 * 只读，不调模型、不探测、不写裁定文件。`read` 是本命令已有的同根蓝图读取结果，给了就不再读。
 */
function storyReviewVisual(projectRoot, feature, read = null) {
  const native = loadNative(projectRoot);
  const id = featureIdentity(projectRoot, feature);
  if (id.status !== 'ok' || !id.dir) return { status: 'invalid', issues: id.issues ?? [] };
  const blueprintId = feature;
  read ??= readBlueprint(projectRoot, blueprintId, 'draft');
  if (read.status !== 'ok') return { status: read.status, issues: read.issues ?? [] };
  const adopted = read.source_index;
  const own = adopted.requirements[0];
  if (adopted.problems.length) return { status: 'invalid', issues: adopted.problems.map(message => ({ code: 'adopted_source_invalid', message })) };
  if (!own?.versions.length) {
    return { status: 'invalid', issues: [{ code: 'story_design_input_missing', message: '蓝图没有引用本需求的来源：视觉裁定无从取来源' }] };
  }
  const files = readSourceFiles(projectRoot, [...own.files, ...own.answers].filter(f => ['text', 'evidence', 'answer'].includes(f.role)));
  if (files.problems.length) return { status: 'invalid', issues: files.problems.map(message => ({ code: 'adopted_source_invalid', message })) };
  const texts = files.files.map(f => `<<${f.path}>>
${Buffer.from(f.bytes).toString('utf8')}`);
  if (!files.files.some(f => f.role === 'text')) {
    return { status: 'invalid', issues: [{ code: 'requirement_text_missing', message: '采用的来源里没有需求阅读原文：来源不足，视觉裁定不做' }] };
  }
  const sourcesSha = sourcesIdentity([...adopted.sources, ...own.files, ...adopted.projectFiles, ...adopted.authorityFiles, ...own.answers]);
  const ref = read.blueprint_ref;
  const executionIdentity = `story:${feature}:${blueprintId}:${ref.revision}:${ref.artifact_sha256}`;
  const cfg = native.module('config.ts').loadFrameworkConfig(native.root);
  const adapter = cfg?.agent_adapter ?? undefined;
  let probe;
  let ocrAvailable;
  try {
    probe = native.module('scripts/utils/multimodal-probe.ts').resolveContextAdapterImageInput(native.root, native.frameworkRoot, adapter);
    const profileDir = native.module('profile-loader.ts').loadResolvedProfile(native.root, cfg, native.frameworkRoot).profileDir;
    ocrAvailable = native.module('scripts/utils/fidelity-shared.ts').resolveOcrAvailableForRun(native.root, profileDir, adapter) === true;
  } catch (e) {
    return failure('invalid', e);
  }
  const hasVision = probe?.supported === true;
  const routing = native.module('scripts/utils/fidelity-shared.ts').resolveFidelityRoutingDecision({
    requirementText: texts.join('\n\n'), requirementSha: sourcesSha, executionIdentity,
    capability: { hasVision, ocrAvailable, reviewVision: hasVision },
  });
  const fact = `静态 adapter 参考：${hasVision ? '声明支持图输入' : '声明不支持图输入'}（adapter ${probe?.adapter ?? adapter ?? '未配置'}，${probe?.reason ?? '无说明'}；OCR ${ocrAvailable ? '就绪' : '不可用'}；实际能否读图以当前执行体直接调用正式读图工具的结果为准，静态声明不提前否决也不自动签收）；`
    + `原生保真路由 effective=${routing.effective}、strictness=${routing.strictness}、defer=${routing.defer}（决定 ${routing.decision?.decision_id ?? '—'}）`;
  return { status: 'ok', issues: [], blueprint_ref: ref, sources_sha256: sourcesSha,
    execution_identity: executionIdentity, adapter: adapter ?? null, model_pin: null,
    capability: { has_vision: hasVision, image_input: probe?.imageInput ?? null, source: probe?.reason ?? null, ocr_available: ocrAvailable },
    routing, fact };
}

/** 施工单位内容修订：stdin 给原生 revisions 数组，原样交 `reviseChangeUnitContent`；被拒或忙退出 1 并带原生代码。 */
function changeUnitRevise(projectRoot, blueprintId, revisions) {
  const native = loadNative(projectRoot);
  if (!Array.isArray(revisions)) return { status: 'invalid', issues: [{ code: 'revisions_not_array', message: 'stdin 要是原生 revisions 数组' }] };
  try {
    const r = native.module('scripts/utils/change-unit-design-preparation.ts').reviseChangeUnitContent(native.root, blueprintId, revisions);
    if (r.busy) return { status: 'busy', busy: r.busy, issues: [{ code: 'busy', message: r.busy }] };
    return { status: 'ok', revised: r.revised.map(u => String(u.changeUnit?.change_unit_id ?? '')), unchanged: r.unchanged,
      review: r.reviewDocument ?? null, issues: [] };
  } catch (e) {
    return failure(e?.code ? 'rejected' : 'invalid', e);
  }
}

/**
 * 阶段审查报告目录：原生 `featurePhaseReportsDir` 给出的绝对路径（含工程配置的 reports_dir_pattern）。
 * 唯一消费者是阶段报告核对；解析失败返回原生的错误，不回落默认目录。
 *
 * @returns {{dir: string}|{error: string}}
 */
export function phaseReportsDir(projectRoot, feature, phase) {
  try {
    const native = loadNative(projectRoot);
    return { dir: native.module('config.ts').featurePhaseReportsDir(native.root, feature, phase, native.frameworkRoot) };
  } catch (e) {
    return { error: String(e?.message ?? e).split(/\r?\n/)[0] };
  }
}

/** 本阶段产物所在的目录，取原生身份给出的位置；身份认不出时为 null，由调用方报原生给的问题，不自拼目录。 */
export function featureDir(projectRoot, feature) {
  return featureIdentity(projectRoot, feature).dir ?? null;
}

/** 原生 `resolveFeatureArtifact` 的统一路径解析：返回绝对/相对路径与存在性，不自行拼目录。 */
export function resolveFeatureArtifact(projectRoot, feature, name) {
  const native = loadNative(projectRoot);
  const resolved = native.module('config.ts').resolveFeatureArtifact(native.root, feature, name);
  return { ...resolved, relPath: rel(native.root, resolved.actualPath), canonicalRel: rel(native.root, resolved.canonicalPath) };
}

/** 需求材料索引：`files` 视图（相对需求目录的路径 → 来源、版本、角色、完整摘要）与来源版本；兼容 schema=1 新索引。读不出为 null。 */
function requirementIndex(native, root) {
  let index;
  try {
    index = JSON.parse(fs.readFileSync(path.join(native.root, ...root.split('/'), 'AR', 'story-src', 'materials.json'), 'utf8'));
  } catch {
    return null;
  }
  if (Array.isArray(index?.files) && Array.isArray(index?.sources)) return index;
  if (index?.schema !== 1 || !Array.isArray(index?.items)) return null;
  const files = [], bySource = new Map();
  for (const top of index.items) {
    const sid = String(top?.id ?? top?.source_id ?? '');
    for (const it of [...(Array.isArray(top?.history) ? top.history : []), top]) {
      const ver = Number(it?.version ?? top?.version ?? 1), kind = String(it?.kind ?? top?.kind ?? 'local');
      const sp = typeof it?.source === 'string' ? it.source : (it?.source?.path ?? ''), dir = it?.dir ?? top?.dir ?? (sp.includes('/') ? sp.slice(0, sp.lastIndexOf('/')) : null);
      const origSha = it?.source?.sha256 ?? it?.sha256;
      if (sp && origSha) files.push({ path: sp, sha256: origSha, role: 'original', source_id: sid, version: ver, kind, dir });
      if (it?.reading?.path && it?.reading?.sha256) files.push({ path: it.reading.path, sha256: it.reading.sha256, role: 'text', source_id: sid, version: ver, kind, dir });
      for (const a of (Array.isArray(it?.assets) ? it.assets : [])) if (a?.path && a?.sha256) files.push({ path: a.path, sha256: a.sha256, role: 'image', source_id: sid, version: ver, kind, dir });
      bySource.set(sid, [...(bySource.get(sid) ?? []), { version: ver, kind, original: sp && origSha ? { path: sp, sha256: origSha } : null, readable: it?.reading ?? null }]);
    }
  }
  for (const [dp, d] of Object.entries(index.drafts ?? {})) {
    const versions = [];
    for (const v of d?.versions ?? []) {
      if (!v?.readable?.path || !v?.readable?.sha256) continue;
      files.push({
        path: v.readable.path, sha256: v.readable.sha256, role: 'text',
        source_id: `draft:${dp}`, version: v.version, kind: 'draft',
        components: Array.isArray(v.components) ? v.components : [],
        dir: v.readable.path.includes('/') ? v.readable.path.slice(0, v.readable.path.lastIndexOf('/')) : null,
      });
      versions.push({ version: v.version, kind: 'draft', original: null, readable: v.readable });
    }
    const last = d?.versions?.at(-1);
    if (last?.readable?.path) {
      files.push({
        path: dp, sha256: last.current_sha256 ?? last.readable.sha256, role: 'text',
        source_id: `draft:${dp}`, version: last.version, kind: 'draft',
        components: Array.isArray(last.components) ? last.components : [],
        reference: { path: last.readable.path, sha256: last.readable.sha256 },
      });
    }
    if (versions.length) bySource.set(`draft:${dp}`, versions);
  }
  return { ...index, files, sources: [...bySource.entries()].map(([source_id, versions]) => ({ source_id, kind: versions[0]?.kind ?? 'local', versions })) };
}

/** 一行登记文件换成工程相对路径与 `sha256:<64 位>`。 */
const fileOf = (root, row) => ({ path: `${root}/${row.path}`, sha256: `sha256:${row.sha256}`, role: row.role,
  source_id: row.source_id, version: row.version, kind: row.kind, dir: row.dir });

/** Markdown 正文里的本地链接与图片目标（相对它自己），按 `markdownLinks` 的完整目标读法；外部链接与文内锚点不算。 */
function localTargets(text, fromDir) {
  const out = [];
  for (const line of String(text).split(/\r?\n/)) {
    for (const { target } of markdownLinks(line).links) {
      if (!target || /^[a-z][a-z0-9+.-]*:/i.test(target) || /^[#/]/.test(target)) continue;
      let file;
      try { file = decodeURIComponent(target.split(/[?#]/)[0]); } catch { continue; }
      if (file) out.push(path.posix.normalize(path.posix.join(fromDir, file)));
    }
  }
  return out;
}

/** 来源引用连同它在蓝图里的位置：provenance 取 source_ref（原生 validateOwnedCollections 覆盖的各集合，含合同对象自身）。
 * 设计实体（视图节点与运行数据流、关系、决定与缺口、合同对象）自身的 provenance 标 `design`：它说这个设计对象依据什么形成，
 * 可以指登记的材料，也可以指本蓝图设计目录里的设计记录；蓝图根与 discovery 事实的来源是事实材料。
 * 合同各段的 source_ref 是契约权威，见 `authorityRefs`。 */
function refsOf(blueprint) {
  const support = [];
  const conflicts = [];
  const put = (list, ref, where, provenance = null, design = false) => {
    if (typeof ref === 'string' && ref.trim()) list.push({ path: ref.trim(), where, provenance, design });
  };
  const prov = (list, obj, where, design = false) => put(list, obj?.provenance?.source_ref, where, obj?.provenance ?? null, design);
  prov(support, blueprint, 'provenance');
  (blueprint?.discovery?.inputs?.current_scope_items ?? []).forEach((it, i) => {
    put(support, it?.source_ref ?? it?.provenance?.source_ref, `discovery.inputs.current_scope_items[${it?.item_id ?? i}]`, it?.provenance ?? null);
  });
  (blueprint?.discovery?.facts ?? []).forEach((f, i) => prov(support, f, `discovery.facts[${f?.fact_id ?? i}]`));
  (blueprint?.discovery?.requirement_traceability ?? []).forEach((t, i) => {
    put(support, t?.source_ref ?? t?.provenance?.source_ref, `discovery.requirement_traceability[${t?.item_id ?? i}]`, t?.provenance ?? null);
  });
  (blueprint?.design_views ?? []).forEach((v, i) => {
    (v?.nodes ?? []).forEach((n, j) => prov(support, n, `design_views[${v?.view_id ?? i}].nodes[${n?.node_id ?? j}]`, true));
    (v?.runtime_data_flows ?? []).forEach((n, j) => prov(support, n, `design_views[${v?.view_id ?? i}].runtime_data_flows[${j}]`, true));
  });
  (blueprint?.relations ?? []).forEach((r, i) => prov(support, r, `relations[${r?.relation_id ?? i}]`, true));
  for (const key of ['decisions', 'gaps']) {
    (blueprint?.decisions_and_gaps?.[key] ?? []).forEach((d, i) =>
      prov(support, d, `decisions_and_gaps.${key}[${d?.decision_id ?? d?.gap_id ?? i}]`, true));
  }
  (blueprint?.contracts ?? []).forEach((c, i) => prov(support, c, `contracts[${c?.contract_id ?? i}]`, true));
  (blueprint?.discovery?.conflicts ?? []).forEach((c, i) => {
    prov(conflicts, c, `discovery.conflicts[${i}]`);
    (c?.sources ?? []).forEach((s, j) => (typeof s === 'string'
      ? put(conflicts, s, `discovery.conflicts[${i}].sources[${j}]`)
      : put(conflicts, s?.source_ref ?? s?.provenance?.source_ref, `discovery.conflicts[${i}].sources[${j}]`)));
  });
  return { support, conflicts };
}

/** 契约各段的权威引用，位置与原生 `validateBlueprintContracts` 逐段核对的相同：operation、DTO 及字段、mappings、errors、idempotency、nfr。 */
function authorityRefs(blueprint) {
  const out = [];
  (blueprint?.contracts ?? []).forEach((c, i) => {
    const id = c?.contract_id ?? i;
    const parts = [['operation', c?.operation], ['request_dto', c?.request_dto], ['response_dto', c?.response_dto],
      ...(c?.request_dto?.fields ?? []).map((f, j) => [`request_dto.fields[${j}]`, f]),
      ...(c?.response_dto?.fields ?? []).map((f, j) => [`response_dto.fields[${j}]`, f]),
      ...(c?.mappings ?? []).map((m, j) => [`mappings[${j}]`, m]),
      ['errors', c?.errors], ['idempotency', c?.idempotency], ['nfr', c?.nfr]];
    for (const [at, part] of parts) {
      if (typeof part?.source_ref === 'string' && part.source_ref.trim()) out.push({ ref: part.source_ref.trim(), where: `contracts[${id}].${at}` });
    }
  });
  return out;
}

/** 无片段的规范工程相对路径；越出工程根或不是相对路径为 null（原生按自己的规则报）。 */
function projectFile(native, ref) {
  try {
    return path.posix.normalize(native.module('scripts/utils/project-relative-path.ts')
      .validateProjectRelativePath(native.root, String(ref ?? '').split('#')[0], 'source_ref'));
  } catch {
    return null;
  }
}

/** 带 scheme 前缀的出处（如 `interview:…`）：原生合法的非文件出处，不按工程文件读。 */
const withScheme = ref => /^[A-Za-z][A-Za-z0-9+.-]*:/.test(String(ref ?? ''));

/**
 * 契约权威文件的规范工程相对路径，按原生契约 loader 的同一读法：相对路径解析到工程根之下即可（含 `a/../b` 这类等价写法），
 * 绝对路径、带协议或越出工程根为 null（原生对它们报问题）。
 */
function authorityFile(native, ref) {
  const rel = String(ref ?? '').split('#')[0];
  if (!rel.trim() || path.isAbsolute(rel) || withScheme(rel)) return null;
  const inside = path.relative(native.root, path.resolve(native.root, rel));
  if (!inside || inside === '..' || inside.startsWith(`..${path.sep}`) || path.isAbsolute(inside)) return null;
  return inside.split(path.sep).join('/');
}

/** 契约权威文件此刻的原始字节：文件 → 字节（读不到为 null）。原生核对前后各取一次，判读取期间有没有被改写。 */
function authorityBytes(native, blueprint) {
  const out = new Map();
  for (const { ref } of authorityRefs(blueprint)) {
    const file = authorityFile(native, ref);
    if (!file || out.has(file)) continue;
    try { out.set(file, fs.readFileSync(path.join(native.root, ...file.split('/')))); } catch { out.set(file, null); }
  }
  return out;
}

const sameBytes = (a, b) => a.size === b.size && [...a].every(([f, x]) => {
  const y = b.get(f);
  return x === null ? y === null : Boolean(y) && x.equals(y);
});

/**
 * 契约权威：原生已逐段核过的引用与它们所在的文件。原生对契约权威没有报问题时，每份文件给出这次核对时的原字节摘要；
 * 有问题时整组不完整（`sha256` 为 null），原生问题原样保留，不按段落拆开放行。
 */
function authorityOf(native, blueprint, checked) {
  const refs = authorityRefs(blueprint);
  const issues = checked.issues.filter(i => String(i?.id ?? '').startsWith('blueprint_contract_authority_'))
    .map(i => ({ id: i.id, path: i.path, message: i.message }));
  const exact = new Map();
  const files = new Map();
  for (const r of refs) {
    const file = authorityFile(native, r.ref);
    if (!file) continue;
    exact.set(r.ref, file);
    if (!files.has(file)) files.set(file, { path: file, sha256: null, role: 'contract_authority', refs: [] });
    files.get(file).refs.push({ ref: r.ref, where: r.where });
  }
  if (!issues.length) {
    for (const f of files.values()) {
      const bytes = checked.bytes.get(f.path);
      if (bytes) f.sha256 = `sha256:${crypto.createHash('sha256').update(bytes).digest('hex')}`;
    }
  }
  return { exact, files, issues };
}

/**
 * 蓝图实际依据的来源与本需求的采用版本 —— 真实需求条目、支撑依据、冲突核源与必读人答各自分开，不保存第二份采用清单。
 *
 * - `sources`：原生 `currentScopeItems` 的声明（原引用连同片段、声明摘要、条目身份与 provenance）——真实需求、目标、约束与风险；
 * - `support`：蓝图根、`discovery.facts`、设计视图节点与运行数据流、关系、决定与缺口、合同对象自身的 provenance；
 *   说明文字、reader_guide 指针、示例与被否方案里的同名字段不算；
 * - `conflicts`：`discovery.conflicts` 引的来源，供核源，不算已采用；
 * - `authorityFiles`：合同各段 `source_ref` 指向的契约权威文件（`{path, sha256, role: 'contract_authority', refs: [{ref, where}]}`），
 *   JSON Pointer 与内容由原生契约校验核对，这里不再按材料或文字片段核；原生对契约权威报了问题时整组不完整，问题原样在
 *   `authorityIssues`（`{id, path, message}`）与 `problems` 里，`sha256` 为 null。依据或冲突引用与某段的引用完全相同时就是这一段权威，
 *   记进那份文件的 `refs`；落在权威文件里、却不是原生核过的那一段的引用逐条报出；
 * - 需求 `requirement`（默认蓝图标识，蓝图与需求同根）的材料索引 `files` 视图登记的稳定文件：被需求条目、依据与冲突引用命中的来源版本
 *   就是采用的版本，按版本展开成全部文件（原件、阅读稿、图、会议的 raw/纠偏/阅读件），聚合稿按它那一版固定的组成展开，
 *   Markdown 阅读稿引的登记文件一并加入；图是资源叶子，只取被引的那一份。引用会换版的当前位置（带 `reference` 的别名行）
 *   不算依据，报出它此刻对应的稳定文件；几个版本共用的留存按 provenance 的 `source_revision` 认版本，认不出就报候选；
 *   最新一版人工答复作为独立必读（`answers`），不取决于有没有被引用。
 * - `projectFiles`：支撑与冲突依据引用的需求目录以外的工程文件（`role: 'project_file'`），以及设计实体引用的、
 *   本蓝图 canonical 所在设计目录里的设计记录（`role: 'design_file'`），按原生来源解析（片段要在文件里）读出原始字节摘要，
 *   作为设计来源身份的一部分交给读者；它们不算采用了本需求的材料。带 scheme 前缀的引用（如 `interview:…`，原生合法的非文件出处）
 *   按原生合同保留在 `support`，不当材料。工程文件与设计记录不在或片段不在，逐条报出。
 * 支撑与冲突引用带片段时按原生来源解析核片段。引用落在需求目录里、却既不是登记文件也不是设计目录里设计实体引的设计记录的（含冲突依据），
 * 逐条报出，不静默过滤。
 * 采用版本的 Markdown 阅读稿链到的登记文件，连同它所在的整个版本一起加入，沿着读下去它的图也在。
 *
 * 只在 `readBlueprint` 里随原生完整检查算一次，读者都用读取结果的 `source_index`，不另核一遍。
 *
 * @returns {{status: 'ok'|'incomplete', sources: object[], support: object[], conflicts: object[], projectFiles: object[],
 *   authorityFiles: object[], authorityIssues: object[],
 *   requirements: {requirement: string, root: string, versions: string[], files: object[], answers: object[], conflictFiles: object[]}[],
 *   problems: string[]}}
 */
function sourcesOf(native, blueprint, requirement, checked) {
  const out = { status: 'ok', sources: [], support: [], conflicts: [], projectFiles: [], authorityFiles: [], authorityIssues: [],
    requirements: [], problems: [] };
  const featuresDir = native.module('config.ts').loadFrameworkConfig(native.root).paths?.features_dir ?? 'doc/features';
  const root = `${path.posix.normalize(featuresDir)}/${requirement}`;
  const fileAt = ref => projectFile(native, ref);
  // 本蓝图 canonical 所在的设计目录：取原生这次加载的路径，不按需求名拼
  const designDir = checked.canonicalPath ? `${path.posix.dirname(rel(native.root, checked.canonicalPath))}/` : null;
  const designRecord = (r, file) => Boolean(r.design && designDir && file?.startsWith(designDir));
  for (const item of native.module('scripts/utils/blueprint-requirement-traceability.ts').currentScopeItems(blueprint)) {
    if (!fileAt(item.source_ref)) {
      out.problems.push(`蓝图条目 ${item.item_id} 的来源 ${item.source_ref} 不是工程内路径——设计负责方处理`);
      continue;
    }
    out.sources.push({ path: String(item.source_ref), sha256: String(item.source_sha256 ?? ''), item_id: String(item.item_id),
      kind: item.kind, provenance: item.provenance ?? null, where: `discovery.inputs.current_scope_items[${item.item_id}]` });
  }
  const authority = authorityOf(native, blueprint, checked);
  if (authority.issues.length) {
    out.status = 'incomplete';
    out.authorityIssues = authority.issues;
    out.problems.push(...authority.issues.map(i => `契约权威 ${i.path}：${i.message}——设计负责方按原生问题修正契约段或权威文件`));
  }
  // 依据与冲突引用里的契约权威：与某段引用完全相同的就是那一段，同文件的其它位置原生没有核过
  const notAuthority = (r) => {
    const exact = authority.exact.get(r.path);
    if (exact) {
      authority.files.get(exact).refs.push({ ref: r.path, where: r.where });
      return false;
    }
    const file = authorityFile(native, r.path);
    if (file && authority.files.has(file)) {
      out.problems.push(`${r.where} 引用的 ${r.path} 落在契约权威文件 ${file}，不是 contracts 里原生核过的那一段：`
        + '权威文件的内容只经契约段的 source_ref 由原生核对——设计负责方处理');
      return false;
    }
    return true;
  };
  const inRoot = (file) => file && file.startsWith(`${root}/`);
  const index = requirementIndex(native, root);
  const registered = file => Boolean(index?.files?.some(x => `${root}/${x.path}` === file));
  const refs = refsOf(blueprint);
  for (const r of [...refs.support, ...refs.conflicts]) {
    const file = fileAt(r.path) ?? authorityFile(native, r.path), badKind = r.provenance?.source_kind === 'human', badStrength = r.provenance?.evidence_strength === 'authoritative';
    if (inRoot(file) && !registered(file) && (badKind || badStrength)) {
      out.problems.push(`${r.where} 引用的未登记本地文件 ${file} 不得声明 ${badKind ? 'source_kind=human' : 'evidence_strength=authoritative'}：本需求未登记自建记录最高仅认 observed，人工裁决须走正式人答或 /story update`);
    }
  }
  const support = refs.support.filter(notAuthority);
  const conflicts = refs.conflicts.filter(notAuthority);
  out.support = support;
  out.conflicts = conflicts;
  out.authorityFiles = [...authority.files.values()].sort((a, b) => (a.path < b.path ? -1 : a.path > b.path ? 1 : 0));
  // 支撑与冲突引用按原生来源解析：片段要在文件里；需求目录以外的现存工程文件读出摘要，进来源身份
  const resolve = native.module('scripts/utils/blueprint-requirement-traceability.ts').resolveCurrentScopeSource;
  const exists = (file) => { try { return fs.statSync(path.join(native.root, ...file.split('/'))).isFile(); } catch { return false; } };
  const design = new Set();
  for (const [use, list] of [['support', support], ['conflict', conflicts]]) {
    for (const r of list) {
      const file = fileAt(r.path);
      const record = designRecord(r, file) && !registered(file);
      if (record) design.add(r);
      if (!file || withScheme(r.path)) continue;
      if (!exists(file)) {
        // 需求目录里别的文件由下面按材料索引核；设计记录与需求目录以外的工程文件在这里报
        if (record || !inRoot(file)) {
          out.problems.push(`${r.where} 引用的${record ? '设计记录' : '工程文件'} ${r.path} 不在——设计负责方补上这份文件或改正引用`);
        }
        continue;
      }
      try {
        const got = resolve(native.root, r.path);
        if (!inRoot(file)) out.projectFiles.push({ path: file, sha256: got.source_sha256, role: 'project_file', use, where: r.where });
        else if (record) out.projectFiles.push({ path: file, sha256: got.source_sha256, role: 'design_file', use, where: r.where });
      } catch (e) {
        out.problems.push(`${r.where} 引用的 ${r.path} 解析不了：${String(e?.message ?? e).split(/\r?\n/)[0]}——设计负责方按原文修正片段`);
      }
    }
  }
  const cited = [...out.sources, ...support.filter(r => !design.has(r))].map(r => ({ ...r, file: fileAt(r.path) }));
  if (!index) {
    if (cited.some(r => inRoot(r.file))) out.problems.push(`需求 ${requirement} 的材料索引读不出来（或不是本版带 files 视图的索引）——重跑 \`story-cli import\` 重建`);
    return out;
  }
  // 同一路径可以是几个来源版本共用的留存（同字节的原件、共享的图）：按路径分组，不让最后一行盖掉来源身份
  const versionKey = r => `${r.source_id}@${r.version}`;
  const rows = new Map();
  for (const r of index.files) {
    const at = `${root}/${r.path}`;
    const group = rows.get(at) ?? [];
    if (!group.some(x => versionKey(x) === versionKey(r))) group.push(r);
    rows.set(at, group);
  }
  const stable = index.files.filter(r => !r.reference);
  const isImage = group => group.every(r => r.role === 'image');
  const versionOf = r => (index.sources ?? []).find(s => s?.source_id === r.source_id)?.versions?.find(x => x?.version === r.version);
  const reading = (r) => {
    const v = versionOf(r);
    return `${root}/${(v?.readable ?? v?.original)?.path ?? r.path}`;
  };
  // 图作资源叶子：只取这份文件，不声称采用了含它的版本；单独一份界面图本身就是一个来源版本，引它就是采用它
  const leaf = group => ({ ...fileOf(root, group[0]), dir: null, ...(group.length > 1 ? { source_id: null, version: null } : {}) });
  const ownImage = group => group.length === 1 && versionOf(group[0])?.original?.path === group[0].path;
  // 一处引用落到哪个来源版本：当前位置（别名）不是依据，报出对应的稳定文件；几个版本共用的留存按 provenance 写明的版本认，
  // 认不出就列候选阅读稿；图是资源叶子，只取这份文件、不把含它的版本都算采用。叶子按用途各自归集（采用、冲突核源）
  const pick = (r, file, label, leaves) => {
    const group = rows.get(file);
    if (!group) {
      out.problems.push(`${r.where} 引用的${label} ${file} 不是需求 ${requirement} 材料索引登记的文件（不在或没导入）——设计负责方按材料索引 files 同步`);
      return null;
    }
    const alias = group.find(x => x.reference);
    if (alias) {
      out.problems.push(`${r.where} 引用的${label} ${file} 是会换版的当前位置，不是依据：它此刻对应 ${root}/${alias.reference.path}`
        + `（${versionKey(alias)}）——设计负责方把引用改成这份稳定文件`);
      return null;
    }
    const named = String(r.provenance?.source_revision ?? '').trim();
    const explicitMatVer = (() => {
      const mv = r.provenance?.material_version;
      if (mv !== undefined && mv !== null && String(mv).trim()) {
        const cleanVer = String(mv).trim().replace(/^v/i, '');
        return { source_id: group.length === 1 ? group[0].source_id : null, version: cleanVer, raw: `v${cleanVer}` };
      }
      const m = named.match(/^(.+)@v?(\d+)$/i);
      if (!m) return null;
      const knownIds = new Set(index.files.map(x => x.source_id).filter(Boolean));
      return (knownIds.has(m[1]) || group.some(x => x.source_id === m[1]))
        ? { source_id: m[1], version: m[2], raw: named }
        : null;
    })();
    if (explicitMatVer) {
      const matched = group.find(x => (!explicitMatVer.source_id || x.source_id === explicitMatVer.source_id) && String(x.version) === explicitMatVer.version);
      if (!matched) {
        out.problems.push(`${r.where} 引用的${label} ${file} 声明材料版本 ${explicitMatVer.raw} 与导入记录稳定版本 ${group.map(x => `${x.source_id}@v${x.version}`).join('、')} 不一致——设计负责方改引实际已导入版本或先重新导入`);
        return null;
      }
      if (isImage(group) && !ownImage(group)) {
        if (!leaves.has(file)) leaves.set(file, leaf([matched]));
        return null;
      }
      return versionKey(matched);
    }
    if (isImage(group) && !ownImage(group)) {
      if (!leaves.has(file)) leaves.set(file, leaf(group));
      return null;
    }
    const hit = group.length === 1 ? group[0] : group.find(x => `${x.source_id}@v${x.version}` === named);
    if (!hit) {
      out.problems.push(`${r.where} 引用的${label} ${file} 是 ${group.map(versionKey).join('、')} 共用的留存，认不出是哪一版`
        + `——设计负责方改引那一版的阅读稿：${[...new Set(group.map(reading))].join('、')}`);
      return null;
    }
    return versionKey(hit);
  };
  const adopted = new Set();
  const conflicted = new Set();
  const adoptedLeaves = new Map();
  const conflictLeaves = new Map();
  for (const r of cited) {
    if (!inRoot(r.file)) continue;
    const key = pick(r, r.file, '', adoptedLeaves);
    if (key) adopted.add(key);
  }
  for (const r of conflicts) {
    const file = fileAt(r.path);
    if (!inRoot(file) || design.has(r)) continue;
    const key = pick(r, file, '冲突依据', conflictLeaves);
    if (key) conflicted.add(key);
  }
  // 版本展开：只取稳定行。聚合稿按它这一版固定的组成展开；阅读稿链到的登记文件连同它的整个版本加入（图只取那一份），
  // 新加入的阅读稿接着读，直到没有新版本；末尾补上这一用途直接引的与链到的图。阅读稿链到会换版的当前位置是生产缺口，报出来
  const expand = (seed, use, leaves) => {
    const keys = new Set(seed);
    const queue = [...keys];
    const files = [];
    while (queue.length) {
      const key = queue.shift();
      for (const r of stable.filter(x => versionKey(x) === key)) {
        const f = fileOf(root, r);
        files.push(f);
        for (const c of r.components ?? []) {
          const k = String(c);
          if (!keys.has(k)) { keys.add(k); queue.push(k); }
        }
        if (f.role !== 'text' || !/\.md$/i.test(f.path)) continue;
        let text;
        try { text = fs.readFileSync(path.join(native.root, ...f.path.split('/')), 'utf8'); } catch { continue; }
        for (const target of localTargets(text, path.posix.dirname(f.path))) {
          const group = rows.get(target);
          if (!group) continue;
          if (group.some(x => x.reference)) {
            if (use) out.problems.push(`${f.path} 链到会换版的当前位置 ${target}：稳定阅读稿要链当时那一份，重跑导入改写`);
            continue;
          }
          if (isImage(group)) {
            if (!files.some(x => x.path === target) && !leaves.has(target)) leaves.set(target, leaf(group));
            continue;
          }
          for (const row of group) {
            if (!keys.has(versionKey(row))) { keys.add(versionKey(row)); queue.push(versionKey(row)); }
          }
        }
      }
    }
    for (const [file, f] of leaves) if (!files.some(x => x.path === file)) files.push(f);
    return files;
  };
  const files = expand(adopted, true, adoptedLeaves);
  const answers = (() => {
    const mine = (index.sources ?? []).find(s => s?.kind === 'answer');
    const last = mine?.versions?.at(-1);
    return last ? index.files.filter(r => r.source_id === mine.source_id && r.version === last.version).map(r => fileOf(root, r)) : [];
  })();
  out.requirements.push({ requirement, root,
    versions: [...new Set(files.map(f => f.dir).filter(Boolean))].sort(), files, answers,
    conflictFiles: expand(new Set([...conflicted].filter(k => !adopted.has(k))), false, conflictLeaves) });
  return out;
}

/** 设计来源的身份：给定的 [来源, 摘要] 去重排序后的 SHA-256。成文登记与视觉裁定传「采用来源＋必读人答」，按它认依据换没换。 */
export function sourcesIdentity(sources) {
  const rows = [...new Map(sources.map(s => [`${s.path}\0${s.sha256}`, [String(s.path), String(s.sha256)]])).values()]
    .sort((a, b) => (a[0] < b[0] ? -1 : a[0] > b[0] ? 1 : a[1] < b[1] ? -1 : a[1] > b[1] ? 1 : 0));
  return crypto.createHash('sha256').update(JSON.stringify(rows)).digest('hex');
}

/**
 * 读声明了摘要的来源：每项的原引用（可带片段）交原生 `resolveCurrentScopeSource`（工程内路径、原字节、片段定位、摘要），
 * 实际摘要要等于声明的 `sha256:<64 位十六进制>`。成功项保留输入的字段，加原生校验后的无片段工程路径 `file_path` 与原字节；
 * 失败项不给字节，按原引用记进 `excluded`（原因）与 `problems`。同一引用同一声明本次只读一次。
 *
 * @param {{path: string, sha256: string}[]} entries
 * @returns {{files: object[], excluded: Map<string,string>, problems: string[]}}
 */
export function readSourceFiles(projectRoot, entries) {
  const native = loadNative(projectRoot);
  const resolve = native.module('scripts/utils/blueprint-requirement-traceability.ts').resolveCurrentScopeSource;
  const guard = native.module('scripts/utils/project-relative-path.ts');
  const out = { files: [], excluded: new Map(), problems: [] };
  const seen = new Map();
  for (const entry of entries) {
    const key = `${entry.path}\0${entry.sha256}`;
    if (!seen.has(key)) {
      const got = {};
      if (!/^sha256:[0-9a-f]{64}$/.test(String(entry.sha256 ?? ''))) {
        got.why = `声明的摘要 ${entry.sha256 || '（空）'} 不是 sha256:<64 位十六进制>`;
      } else {
        try {
          const r = resolve(native.root, String(entry.path));
          if (r.source_sha256 === entry.sha256) {
            got.bytes = r.bytes;
            got.file = path.posix.normalize(guard.validateProjectRelativePath(native.root, String(entry.path).split('#')[0], 'source_ref'));
          } else got.why = `原始字节摘要 ${r.source_sha256} 与声明的 ${entry.sha256} 不符`;
        } catch (e) {
          got.why = String(e?.message ?? e).split(/\r?\n/)[0];
        }
      }
      seen.set(key, got);
      if (got.why) out.problems.push(`${entry.path}：${got.why}`);
    }
    const got = seen.get(key);
    if (got.bytes) out.files.push({ ...entry, file_path: got.file, bytes: got.bytes });
    else out.excluded.set(entry.path, got.why);
  }
  return out;
}

/**
 * 一个 Feature 此刻的实际实现文件：原生 `diff-scope.implementationFiles` 合并契约预测的引用与有效基线以来的实际源码变更，
 * 只取现存文件；预测只是线索，不是写授权。`baseline` 是同一输入的原生基线结论（基线可得且原生比得出实际变更）：
 * 不可得时集合只剩预测引用，
 * 缺实体、没有调用这类要靠完整实际变更才下得了的结论不能下。
 *
 * runId 只用于这个 Feature：调用方给的阶段上下文优先，其次原生 harness 给当前阶段注入的 `MAISON_GOAL_RUN_ID`；
 * 都没有按原生无 run 基线读，不去找最近的 run。
 */
export function implementationInputs(projectRoot, feature, predicted, modules = [], runId = undefined) {
  const native = loadNative(projectRoot);
  const run = runId || process.env.MAISON_GOAL_RUN_ID?.trim() || undefined;
  const git = native.module('scripts/utils/git-diff.ts');
  let baseline;
  try {
    baseline = git.resolveEffectiveDiffBaseline(native.root, feature, run);
    // 基线可得还要比得出来（不是 git 仓库、基线提交不可达时原生比不出实际变更）
    const diff = baseline.available ? git.diffChangedFilesWithStatus({ projectRoot: native.root, baseRef: baseline.baseSha }) : null;
    if (diff && !diff.executed) baseline = { available: false, reason: diff.error ?? '实际变更比不出来' };
  } catch (e) {
    baseline = { available: false, reason: e?.message ?? String(e) };
  }
  const files = native.module('scripts/utils/diff-scope.ts').implementationFiles(native.root, feature, { files: predicted, modules }, run);
  return { files, baseline: baseline.available ? { available: true, source: baseline.source ?? null }
    : { available: false, reason: baseline.reason ?? '原生没有给出原因' } };
}

/**
 * 原生 UT 结构映射只读读取：沿原生 acceptance-review-strength 同款 `ctx/host/goalRunId` 组法调用
 * `loadUtCoverageTargets / inspectCoverageEvidence / loadDagFiles / readUtAcceptanceCases`，
 * 返回指定验收条目的正式映射（`formal`）与候选用例（`candidates`），禁止以目录搜号或聚合报告补出覆盖。
 */
export function readUtStructuralMapping(projectRoot, feature, { acceptance, contracts, runId = undefined, items = [] } = {}) {
  const native = loadNative(projectRoot);
  try {
    const { isCapabilitySkipped } = native.module('capability-registry.ts');
    const { loadFrameworkConfig } = native.module('config.ts');
    const { loadResolvedProfile } = native.module('profile-loader.ts');
    const { getLastProfileHarnessLoadError, tryLoadUtHostImpl } = native.module('profile-host-loader.ts');
    const { SpecLoader } = native.module('scripts/utils/spec-loader.ts');
    const ut = native.module('scripts/check-ut.ts');
    const profile = loadResolvedProfile(native.root, loadFrameworkConfig(native.root), native.frameworkRoot);
    if (profile.phasesDisabled?.has('ut') || isCapabilitySkipped(profile, 'ut.compile') || isCapabilitySkipped(profile, 'ut.run')) {
      return { status: 'skipped', reason: '当前 profile 已禁用或跳过 UT 检查', problems: [], byId: {} };
    }
    const host = tryLoadUtHostImpl(profile.profileDir);
    if (!host) {
      return { status: 'unavailable', reason: getLastProfileHarnessLoadError() ?? '找不到当前 profile 的 UT 读取器', problems: [], byId: {} };
    }
    const effectiveRunId = resolveEffectiveRunId(runId);
    const loader = new SpecLoader(native.root, undefined, undefined, native.frameworkRoot);
    const ctx = {
      projectRoot: native.root,
      feature,
      frameworkRoot: native.frameworkRoot,
      harnessRoot: native.harness,
      phase: 'ut',
      resolvedProfile: profile,
      frameworkRel: rel(native.root, native.frameworkRoot),
      phaseRule: loader.loadPhaseRule('ut'),
      featureSpec: { feature, acceptance, contracts },
    };
    const { targetResolution } = ut.loadUtCoverageTargets(ctx, host, effectiveRunId);
    if (targetResolution.mode !== 'cover_feature_change') {
      return {
        status: 'skipped',
        mode: targetResolution.mode,
        reason: `原生 UT 目标解析模式为 ${targetResolution.mode}（非 cover_feature_change），本次不按功能变更全量覆核`,
        problems: [],
        byId: {},
      };
    }
    const problems = [];
    const coverage = ut.inspectCoverageEvidence(ctx);
    if (coverage.status === 'invalid') {
      problems.push(`原生 UT 覆盖映射无效（${coverage.relPath}）：${(coverage.errors ?? []).join('；')}`);
    }
    const dags = ut.loadDagFiles(ctx);
    if (dags.issues?.length) {
      for (const issue of dags.issues) {
        problems.push(`原生 UT DAG 不可解析（${issue.path}）：${issue.error}`);
      }
    }
    if (dags.files.some(({ dag }) => dag?.use_case)) {
      const { useCases, shape_issues } = loader.loadFeatureSpec(feature);
      const ucErrors = (shape_issues ?? []).filter(issue => String(issue).includes('use-cases.yaml'));
      if (ucErrors.length) problems.push(`use-cases.yaml 形状无效：${ucErrors.join('；')}`);
      else ctx.featureSpec.useCases = useCases;
    }
    const resolveCases = ut.readUtAcceptanceCases(ctx, targetResolution.targetCaseView, dags.files, coverage);
    const byId = {};
    for (const item of items) {
      const id = String(item?.id ?? '').trim();
      if (!id) continue;
      const got = resolveCases(item);
      const formal = (got.cases ?? []).filter(c => !c.candidate);
      const candidates = (got.cases ?? []).filter(c => c.candidate);
      byId[id] = {
        formal,
        candidates,
        required: Boolean(got.required),
        evidenceFiles: got.evidenceFiles ?? [],
      };
    }
    return {
      status: 'ok',
      mode: targetResolution.mode,
      coverageStatus: coverage.status,
      coverageRelPath: coverage.relPath ?? null,
      targetFileCount: (targetResolution.targetCaseView ?? []).length,
      problems,
      byId,
    };
  } catch (e) {
    return { status: 'unavailable', reason: String(e?.message ?? e), problems: [], byId: {} };
  }
}

/**
 * 原生设备测试计划结构化 TC → AC 映射读取：复用 `execution-channel-evidence.ts:extractTcAcceptanceRefs`，
 * 只读结构化「关联 AC」列，不从用例名、备注或报告散文抽 AC。
 */
export function readTestingPlanTcRefs(projectRoot, planMd) {
  const native = loadNative(projectRoot);
  const { extractTcAcceptanceRefs } = native.module('scripts/utils/execution-channel-evidence.ts');
  const tcToAc = extractTcAcceptanceRefs(String(planMd ?? ''));
  const acToTcs = new Map();
  for (const [tc, acs] of tcToAc.entries()) {
    for (const ac of acs) {
      const key = String(ac ?? '').trim();
      if (!key) continue;
      const list = acToTcs.get(key) ?? [];
      if (!list.includes(tc)) list.push(tc);
      acToTcs.set(key, list);
    }
  }
  return { tcToAc, acToTcs };
}

/**
 * 读一个原生 Feature（CU 或平铺维护 Feature）在某阶段的输入：身份与蓝图引用，加上当前阶段的原生只读解析结果。
 *
 * 范围已冻结时，按原生阶段调用的同一顺序组装入口参数、跑阶段解析器：用哪份输入、复用、过期与 invalid 全由原生定，
 * 结果原样交出（值经 SpecLoader 规范化）。无 run 的 spec 先按原生恢复并核对原始需求；有 run（`MAISON_GOAL_RUN_ID`）
 * 时范围与需求都以 run 为准，不收调用方给的需求。范围还没冻结时不解析、不代为冻结，只报 `scope: not_frozen`。
 * 只读：不写范围、报告与回执。
 *
 * `spec` 是原生检查器看到的同一份规格（`SpecLoader.loadFeatureSpec`）：冻结时由解析器选定的输入加本阶段自己的产出组成
 * （本阶段的产出按产出核，不拿上游输入顶替），没冻结时是原生按本地文件读出的规格。阶段消费者只读它，不另读文件。
 * `inputs` 是原生对 acceptance / contracts 的解析：resolved 时 `value` 是这次选中的值、`binding` 是原生 InputBinding 原样
 * （`input_id`、`source`、`dependencies`、`source_refs`、`content_fingerprint`），其余状态带原生的 `detail`；
 * `required_outputs` 是本阶段原生要求交出的产物名（允许空数组）；未冻结或未取得时为 `null` 并附 `required_outputs_reason`。输入与本阶段产物是两件事，输入的绑定不为产物背书。
 *
 * @param {{ requirement?: string, requirementFile?: string }} [supplied] 调用方手里的原始需求正文或文件，只在无 run 的 spec 用
 */
function resolveExplicitRunId(supplied) {
  const exp = supplied?.explicitRunId;
  if (exp && typeof exp === 'object') {
    if (exp.kind === 'runless') return { runId: undefined, cacheKey: 'explicit:runless' };
    if (exp.kind === 'run') {
      const rid = String(exp.runId ?? '').trim();
      if (!rid) throw Object.assign(new Error('explicitRunId.kind=run 缺少非空 runId'), { code: 'run_id_invalid' });
      return { runId: rid, cacheKey: `explicit:run:${rid}` };
    }
  }
  const rid = resolveEffectiveRunId(supplied?.goalRunId);
  return { runId: rid, cacheKey: rid ? `env:${rid}` : 'env:' };
}

export function readFeature(projectRoot, feature, phase, supplied = {}) {
  // 同一次任务里同一个 Feature 同一阶段同一 run 身份只解析一次；显式传参或 noCache 跳过缓存
  let runKey = null;
  try { runKey = resolveExplicitRunId(supplied).cacheKey; } catch { runKey = null; }
  const key = runKey !== null && !supplied?.noCache && supplied.requirement === undefined && supplied.requirementFile === undefined
    ? `${path.resolve(projectRoot)}\0${feature}\0${phase}\0${runKey}` : null;
  if (key && features.has(key)) return features.get(key);
  const out = resolveFeature(projectRoot, feature, phase, supplied);
  if (key) features.set(key, out);
  return out;
}

const features = new Map();

/** 原生按阶段组装的规格里，扩展消费的那几份：契约、验收与用例（没有的为 null）。 */
const specOf = spec => ({ contracts: spec.contracts ?? null, acceptance: spec.acceptance ?? null, useCases: spec.useCases ?? null });

function boundRequirementPath(native, feature, resolvedScope, runId, featuresDir, supplied) {
  const { validateProjectRelativePath } = native.module('scripts/utils/project-relative-path.ts');
  const asRel = (file) => {
    try {
      const abs = path.resolve(native.root, file);
      return fs.existsSync(abs) && fs.statSync(abs).isFile() ? rel(native.root, abs) : null;
    } catch { return null; }
  };
  if (supplied?.requirementFile) {
    const r = asRel(supplied.requirementFile);
    if (r) return r;
  }
  const singleDep = (binding) => {
    const hits = bindingDepFiles(native, binding, { resolveRel: true });
    return hits.length === 1 ? hits[0] : null;
  };
  const fromScope = singleDep(resolvedScope?.scope?.request?.requirement_basis);
  if (fromScope) return fromScope;
  if (runId) {
    try {
      const { loadGoalManifestFromRun } = native.module('scripts/utils/goal-manifest.ts');
      const m = loadGoalManifestFromRun(native.root, runId, { feature, featuresDir });
      const hits = (Array.isArray(m?.requirement_source_files) ? m.requirement_source_files : [])
        .map(f => asRel(validateProjectRelativePath(native.root, String(f), 'requirement_source_files'))).filter(Boolean);
      if (hits.length === 1) return hits[0];
    } catch {}
  } else {
    try {
      const { featureRequirementBinding } = native.module('scripts/utils/feature-track.ts');
      const r = singleDep(featureRequirementBinding(native.root, feature));
      if (r) return r;
    } catch {}
  }
  return null;
}

function resolveFeature(projectRoot, feature, phase, supplied) {
  const native = loadNative(projectRoot);
  let parts;
  try {
    parts = resolveIdentityParts(native, feature);
  } catch (e) {
    return { ...failure('invalid', e), required_outputs: null, required_outputs_reason: '未取得：Feature 身份无效' };
  }
  const { kind, featuresDir, dir: featurePath } = parts;
  const out = {
    status: 'ok', identity: { feature, ...kind }, feature_path: rel(native.root, featurePath), phase,
    blueprint_ref: null, blueprint_path: null, design_refs: [], scope: 'not_frozen', assurance: null,
    phase_chain: null, requested_results: null, scope_owner: null, run_id: null, frozen_scope_fingerprint: null, facts_context: null,
    requirement_path: null, inputs: {}, issues: [], required_outputs: null, required_outputs_reason: '执行范围未冻结，本阶段输出要求未取得',
  };
  if (!fs.existsSync(featurePath)) {
    return { ...out, status: 'missing', required_outputs_reason: `未取得：Feature 目录不存在（${out.feature_path}）`,
      issues: [{ code: 'feature_missing', message: `Feature 目录不存在：${out.feature_path}` }] };
  }
  if (kind.kind === 'cu') {
    const cuPath = native.module('scripts/utils/change-unit-path.ts');
    const bpPath = native.module('scripts/utils/component-blueprint-path.ts');
    try {
      const unit = cuPath.loadCanonicalChangeUnit(native.root, kind.blueprintId, kind.changeUnitId).changeUnit;
      bpPath.resolveComponentBlueprintRef(native.root, unit.component_blueprint_ref);
      out.blueprint_ref = unit.component_blueprint_ref;
      const bpFile = bpPath.componentBlueprintPath(native.root, kind.blueprintId);
      if (fs.existsSync(bpFile)) out.blueprint_path = rel(native.root, bpFile);
      out.design_refs = unit.design_refs ?? [];
    } catch (e) {
      return { ...out, ...failure(e?.code === 'component_blueprint_identity_mismatch' ? 'stale' : 'invalid', e),
        required_outputs_reason: `未取得：蓝图或施工单位引用无效（${e?.message ?? e}）` };
    }
  }
  let goalRunId;
  try {
    goalRunId = resolveExplicitRunId(supplied).runId;
  } catch (e) {
    return { ...out, ...failure('invalid', e), required_outputs_reason: `未取得：run 身份冲突（${e?.message ?? e}）` };
  }
  if (supplied.requirement !== undefined && supplied.requirementFile !== undefined) {
    return { ...out, status: 'invalid', required_outputs_reason: '未取得：requirement 与 requirementFile 互斥',
      issues: [{ code: 'requirement_input_conflict', message: 'readFeature 的 requirement 与 requirementFile 互斥，禁止同时传入' }] };
  }
  if (goalRunId && (supplied.requirement !== undefined || supplied.requirementFile !== undefined)) {
    return { ...out, status: 'invalid', required_outputs_reason: '未取得：run 需求覆盖冲突',
      issues: [{ code: 'requirement_override', message: `run ${goalRunId} 的需求以冻结 manifest 为准，不收调用方给的需求` }] };
  }
  try {
    const { resolveEffectiveScopeSource } = native.module('scripts/utils/goal-run-creation.ts');
    const { SpecLoader } = native.module('scripts/utils/spec-loader.ts');
    const resolvedScope = resolveEffectiveScopeSource(native.root, feature, goalRunId);
    out.requirement_path = boundRequirementPath(native, feature, resolvedScope, goalRunId, featuresDir, supplied);
    if (!resolvedScope) {
      if (goalRunId) {
        return { ...out, status: 'invalid', required_outputs_reason: `未取得：run ${goalRunId} 缺少已冻结出生范围`,
          issues: [{ code: 'run_scope_missing', message: `显式 run ${goalRunId} 未找到有效已冻结出生范围` }] };
      }
      // 范围未冻结：不选本阶段输入，只核本地已有文件的形状——坏形状不能等到冻结后才报
      const local = new SpecLoader(native.root, undefined, undefined, native.frameworkRoot).loadFeatureSpec(feature);
      out.issues.push(...(local.shape_issues ?? []).map(message => ({ code: 'feature_spec_shape', message })));
      out.spec = specOf(local);
      if (out.issues.length) out.status = 'invalid';
      return out;
    }
    out.scope = 'frozen';
    out.completion_target = resolvedScope.scope?.completion_target ?? null;
    out.phase_chain = Array.isArray(resolvedScope.scope?.phase_chain) ? [...resolvedScope.scope.phase_chain] : null;
    out.reused_phases = Array.isArray(resolvedScope.scope?.reused_phases) ? [...resolvedScope.scope.reused_phases] : null;
    out.obligations = Array.isArray(resolvedScope.scope?.obligations) ? [...resolvedScope.scope.obligations] : null;
    out.unresolved = Array.isArray(resolvedScope.scope?.unresolved) ? [...resolvedScope.scope.unresolved] : null;
    out.requested_results = Array.isArray(resolvedScope.scope?.requested_results) ? [...resolvedScope.scope.requested_results] : null;
    out.scope_owner = resolvedScope.run_id ? 'run' : (resolvedScope.source ?? 'feature');
    out.run_id = resolvedScope.run_id ?? goalRunId ?? null;
    const { executionScopeFingerprint } = native.module('scripts/utils/execution-scope.ts');
    out.frozen_scope_fingerprint = !out.run_id && resolvedScope.scope ? executionScopeFingerprint(resolvedScope.scope) : null;
    if (Array.isArray(out.phase_chain) && out.phase_chain.length === 0
      && !(out.reused_phases ?? []).some(r => (typeof r === 'string' ? r : r?.phase) === phase)) {
      out.required_outputs_reason = '空链冻结范围无待执行阶段';
      return out;
    }
    const { resolveCapabilityResolutionEntryInput } = native.module('scripts/utils/capability-resolution-entry-input.ts');
    const { resolveCapabilityInputs } = native.module('scripts/utils/capability-resolution.ts');
    const { loadFeatureTrackDecl } = native.module('scripts/utils/feature-track.ts');
    const { resolveFeatureTrack } = native.module('scripts/utils/runtime-policy.ts');
    const { resolveWorkflowSpec } = native.module('workflow-loader.ts');
    const requirement = !goalRunId && phase === 'spec'
      && resolveWorkflowSpec(native.root, { frameworkRoot: native.frameworkRoot }).schema_version === '1.2'
      ? runlessRequirement(native, feature, supplied) : {};
    let entry;
    try {
      entry = resolveCapabilityResolutionEntryInput({
        frameworkRoot: native.frameworkRoot, projectRoot: native.root, feature, phase, featuresDir, goalRunId, ...requirement,
      });
    } catch (e) {
      const msg = String(e?.message ?? e);
      out.facts_context = null;
      return { ...out, ...failure('invalid', e), required_outputs: null, required_outputs_reason: `未取得：原生解析失败（${msg}）` };
    }
    const fc = entry?.factsContext;
    if (fc) {
      if (fc.frozen_scope_fingerprint) out.frozen_scope_fingerprint = fc.frozen_scope_fingerprint;
      out.facts_context = { first_phase: fc.first_phase ?? null, has_baseline: Boolean(fc.baseline),
        baseline_established_by: fc.baseline?.established_by ?? null, rebuild_reason: entry.factsRebuildReason ?? null,
        expected_establishing: fc.baseline?.established_by ?? fc.first_phase ?? null };
    }
    const resolution = resolveCapabilityInputs({
      frameworkRoot: native.frameworkRoot, projectRoot: native.root, feature, phase,
      track: resolveFeatureTrack(loadFeatureTrackDecl(native.root, feature)), ...entry,
    });
    out.assurance = resolution.report.assurance;
    for (const c of resolution.report.capabilities.filter(item => item.state === 'blocked')) {
      const missing = c.inputs.filter(i => i.state !== 'resolved').map(i => `${i.id}=${i.state}`).join('、');
      out.issues.push({ code: 'capability_blocked', message: `${c.id} 被原生判为缺必需输入（${missing || c.applicability_detail || '见原生报告'}）` });
    }
    const spec = resolution.inputs
      ? new SpecLoader(native.root, undefined, undefined, native.frameworkRoot).loadFeatureSpec(feature, resolution.inputs) : null;
    // 原生选中的输入：值是这次选中的那一份，绑定原样交出（来源、依赖、source_refs、内容指纹），不截短、不重算
    for (const [name, value] of Object.entries(resolution.inputs?.values ?? {})) {
      if (!['acceptance', 'contracts', 'use_cases', 'cases'].includes(name)) continue;
      out.inputs[name] = value.state === 'resolved'
        ? { state: 'resolved', binding: value.binding ?? null, value: value.value }
        : { state: value.state, ...(value.detail !== undefined ? { detail: value.detail } : {}),
          ...(value.attempts !== undefined ? { attempts: value.attempts } : {}) };
      if (value.state === 'invalid') out.issues.push({ code: `${name}_invalid`, message: value.detail });
    }
    out.issues.push(...(spec?.shape_issues ?? []).map(message => ({ code: 'feature_spec_shape', message })));
    // 本阶段的规格只取原生 SpecLoader 的结果：本阶段要交的产物缺了就是缺，不拿上游选中的输入回填
    out.spec = spec ? specOf(spec) : null;
    if (out.scope === 'frozen' && entry?.inputContext && Array.isArray(resolution.inputs?.context?.required_outputs)) {
      out.required_outputs = resolution.inputs.context.required_outputs;
      out.required_outputs_reason = null;
    } else {
      out.required_outputs = null;
      out.required_outputs_reason = !entry?.inputContext
        ? '未取得：原生未返回 phase contract 1.1 inputContext'
        : out.assurance === 'blocked'
          ? '未取得：原生阶段解析 blocked，输出要求未确定'
          : '未取得：原生解析未返回 required_outputs 列表';
    }
  } catch (e) {
    return { ...out, ...failure('invalid', e), required_outputs: null, required_outputs_reason: `未取得：原生解析失败（${e?.message ?? e}）` };
  }
  if (out.assurance === 'blocked' || out.issues.length) out.status = 'invalid';
  return out;
}

if (process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  const argv = process.argv.slice(2);
  const opt = k => { const i = argv.indexOf(k); return i >= 0 ? argv[i + 1] : undefined; };
  const root = opt('--project-root');
  const action = opt('--action');
  try {
    const usage = '用法：--project-root <根> --action blueprint --blueprint <id> --purpose draft|delivery [--consume <需求 id>] [--summary]'
      + ' [--report-phases <阶段,阶段>]'
      + ' | --action feature --feature <id> --phase <阶段> [--requirement-file <文件> | --requirement <原文>]'
      + ' | --action sources（stdin 给来源物化 JSON）'
      + ' | --action feedback --blueprint <id> [--questioning-candidate <第7块给的工程相对 candidate.yaml>]（stdin 给设计评审反馈 JSON）'
      + ' | --action feedback-related --blueprint <id> --ref <反馈文件>（stdin 给 feedback_id 列表）'
      + ' | --action feature-identity --feature <逻辑 id> [--report-phases <阶段,阶段>]'
      + ' | --action phase-evidence --feature <逻辑 id> --phases <有序阶段,阶段>'
      + ' | --action phase-closure --feature <逻辑 id> --phase <阶段> [--run-id <runId>] [--attempt-id <attemptId>]'
      + ' | --action disposition --feature <逻辑 id> --phases <有序阶段,阶段>'
      + ' | --action story-review-visual --feature <逻辑需求 id>'
      + ' | --action change-unit-revise --blueprint <id>（stdin 给 revisions 数组）';
    const ACTIONS = ['blueprint', 'feature', 'sources', 'feedback', 'feedback-related',
      'feature-identity', 'phase-evidence', 'phase-closure', 'disposition', 'story-review-visual', 'change-unit-revise'];
    if (!root || !ACTIONS.includes(action)) throw new Error(usage);
    if (action === 'change-unit-revise' && !opt('--blueprint')) throw new Error(usage);
    if (['feature-identity', 'phase-evidence', 'phase-closure', 'disposition', 'story-review-visual'].includes(action) && !opt('--feature')) throw new Error(usage);
    if (action === 'phase-closure' && !opt('--phase')) throw new Error(usage);
    if (['phase-evidence', 'disposition'].includes(action) && !String(opt('--phases') ?? '').trim()) throw new Error(usage);
    if (['feedback', 'feedback-related'].includes(action) && !opt('--blueprint')) throw new Error(usage);
    if (action === 'feedback-related' && !opt('--ref')) throw new Error(usage);
    if (action === 'blueprint' && (!opt('--blueprint') || !['draft', 'delivery'].includes(opt('--purpose') ?? 'draft'))) throw new Error(usage);
    if (action === 'feature' && (!opt('--feature') || !opt('--phase'))) throw new Error(usage);
    const summary = argv.includes('--summary');
    if (summary && action !== 'blueprint') throw new Error(usage);
    const phases = opt('--report-phases') === undefined ? null : [...new Set(opt('--report-phases').split(',').map(s => s.trim()).filter(Boolean))];
    if (phases && (!['blueprint', 'feature-identity'].includes(action) || !phases.length)) throw new Error(usage);
    let doc;
    if (['sources', 'feedback', 'feedback-related', 'change-unit-revise'].includes(action)) {
      try {
        doc = JSON.parse(fs.readFileSync(0, 'utf8'));
      } catch (e) {
        throw new Error(`stdin 不是 JSON（${e?.message ?? e}）`);
      }
    }
    const out = action === 'blueprint' ? readBlueprint(root, opt('--blueprint'), opt('--purpose') ?? 'draft', opt('--consume'), phases)
        : action === 'sources' ? checkSources(root, doc)
          : action === 'feedback' ? checkFeedback(root, opt('--blueprint'), doc, opt('--questioning-candidate'))
            : action === 'feedback-related' ? feedbackRelated(root, opt('--blueprint'), opt('--ref'), doc)
              : action === 'feature-identity' ? featureIdentityReport(root, opt('--feature'), phases)
                : action === 'story-review-visual' ? storyReviewVisual(root, opt('--feature'))
                : action === 'phase-evidence' ? phaseEvidence(root, opt('--feature'), opt('--phases').split(',').map(s => s.trim()).filter(Boolean))
                : action === 'phase-closure' ? readPhaseClosure(root, opt('--feature'), opt('--phase'), { goalRunId: opt('--run-id') })
                : action === 'disposition' ? currentDisposition(root, opt('--feature'), opt('--phases').split(',').map(s => s.trim()).filter(Boolean))
                  : action === 'change-unit-revise' ? changeUnitRevise(root, opt('--blueprint'), doc)
          : readFeature(root, opt('--feature'), opt('--phase'), { requirement: opt('--requirement'), requirementFile: opt('--requirement-file') });
    const { blueprint, ...status } = out;
    process.stdout.write(`${JSON.stringify(summary ? status : out, null, 1)}\n`);
    process.exitCode = out.status === 'ok' ? 0 : 1;
  } catch (e) {
    process.stderr.write(`[framework-access] ${e?.message ?? e}\n`);
    process.exitCode = 2;
  }
}
