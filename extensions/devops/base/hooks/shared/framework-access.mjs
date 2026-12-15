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
  const own = adopted.requirements.find(r => r.requirement === requirement) ?? null;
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

/**
 * 统一解析 `goalRunId`：支持显式参数与 `MAISON_GOAL_RUN_ID` 环境变量，两者同时非空且不等时明确报冲突。
 */
function resolveGoalRunId(suppliedGoalRunId = undefined) {
  const explicit = suppliedGoalRunId !== undefined && suppliedGoalRunId !== null
    ? String(suppliedGoalRunId).trim()
    : '';
  const envRunId = process.env.MAISON_GOAL_RUN_ID?.trim() || '';
  if (explicit && envRunId && explicit !== envRunId) {
    throw Object.assign(
      new Error(`显式 goalRunId（${explicit}）与环境变量 MAISON_GOAL_RUN_ID（${envRunId}）冲突`),
      { code: 'goal_run_id_conflict' },
    );
  }
  return {
    goalRunId: (explicit || envRunId) || undefined,
    explicitGoalRunId: explicit || undefined,
    envGoalRunId: envRunId || undefined,
  };
}

/**
 * 当调用带了 `goalRunId` 但 `resolveEffectiveScopeSource` 未返回范围权威时，核对原生 transfer 与 run manifest，
 * 将缺失出生范围 / 转交失配 / initial_design run / 缺失或损坏 manifest 报成明确原生归属错误，而非静默落回 `not_frozen`。
 */
function assertRunScopeOwnershipWhenUnresolved(native, feature, featuresDir, goalRunId, isExplicit) {
  if (!goalRunId) return;
  const { readFeatureFrozenScope, currentFeatureScopeTransfer } = native.module('scripts/utils/feature-execution-scope.ts');
  const { loadGoalRunManifestFromRun, isInitialDesignManifest } = native.module('scripts/utils/goal-manifest.ts');
  const { assertGoalRunAttachable } = native.module('scripts/utils/goal-run-creation.ts');
  const { resolveWorkflowSpec } = native.module('workflow-loader.ts');

  const record = readFeatureFrozenScope(native.root, feature);
  const transfer = record ? currentFeatureScopeTransfer(record) : undefined;
  if (transfer && transfer.run_id !== goalRunId) {
    throw Object.assign(
      new Error(`feature ${feature} 范围已转交给 run ${transfer.run_id}，与当前 run ${goalRunId} 归属不一致`),
      { code: 'run_ownership_mismatch' },
    );
  }

  let manifest;
  try {
    manifest = loadGoalRunManifestFromRun(native.root, goalRunId, { feature, featuresDir });
  } catch (e) {
    const wrapped = e instanceof Error ? e : new Error(String(e));
    if (!wrapped.code) wrapped.code = 'run_manifest_invalid';
    throw wrapped;
  }
  assertGoalRunAttachable(native.root, manifest);
  if (isInitialDesignManifest(manifest)) {
    throw Object.assign(
      new Error(`run ${goalRunId} 是 initial_design run，不包含施工范围 execution_scope，不能作为 ${feature} 的施工 run 权威`),
      { code: 'initial_design_run_not_construction' },
    );
  }
  const schemaVersion = resolveWorkflowSpec(native.root, { frameworkRoot: native.frameworkRoot }).schema_version;
  if (isExplicit || schemaVersion === '1.2') {
    throw Object.assign(
      new Error(`run ${goalRunId} 缺少出生 execution_scope，不能作为 ${feature} 的冻结范围权威`),
      { code: 'run_birth_scope_missing' },
    );
  }
}

function parseInitialDesignInput(rootOrOpts, maybeOpts) {
  const base = typeof rootOrOpts === 'string'
    ? { ...(maybeOpts && typeof maybeOpts === 'object' ? maybeOpts : {}), projectRoot: rootOrOpts }
    : (rootOrOpts && typeof rootOrOpts === 'object' ? rootOrOpts : {});
  const projectRoot = base.projectRoot ?? base.root;
  const feature = typeof base.feature === 'string' ? base.feature.trim() : '';
  const requirement = typeof base.requirement === 'string' && base.requirement.trim() ? base.requirement : undefined;
  const runId = typeof base.runId === 'string' && base.runId.trim() ? base.runId.trim() : undefined;
  const manifest = base.manifest && typeof base.manifest === 'object'
    ? base.manifest
    : (maybeOpts && typeof maybeOpts === 'object' && 'initial_design' in maybeOpts ? maybeOpts : null);
  return { projectRoot, feature, requirement, runId, manifest };
}

/**
 * 只读查找父 Feature 的 initial_design run，并在找到 manifest 时投影 `projectInitialDesignDelivery`：
 * - 处理 `InitialDesignBirthBusy`、显式 `runId` 需求失配、显式 `runId` 缺失或非 initial_design run 归属错误；
 * - 未指定 `runId` 且无匹配 initial_design run 时干净返回 `{ status: 'none', manifest: null, delivery: null }`。
 */
export function findInitialDesignRun(rootOrOpts, maybeOpts = undefined) {
  const { projectRoot, feature, requirement, runId } = parseInitialDesignInput(rootOrOpts, maybeOpts);
  if (!projectRoot || !feature) {
    const err = Object.assign(new Error('findInitialDesignRun 需要 projectRoot 与 feature'), { code: 'invalid_args' });
    return { ...failure('invalid', err), busy: false, error: err.message, manifest: null, delivery: null };
  }
  const native = loadNative(projectRoot);
  try {
    const {
      findInitialDesignRun: nativeFind,
      InitialDesignBirthBusy,
    } = native.module('scripts/utils/initial-design-delivery.ts');
    const { isInitialDesignManifest, loadGoalRunManifestFromRun } = native.module('scripts/utils/goal-manifest.ts');
    const idParts = resolveIdentityParts(native, feature);

    let manifest = null;
    try {
      manifest = nativeFind({
        projectRoot: native.root,
        feature,
        ...(requirement ? { requirement } : {}),
        ...(runId ? { runId } : {}),
      });
    } catch (e) {
      if (e instanceof InitialDesignBirthBusy || e?.name === 'InitialDesignBirthBusy') {
        const msg = String(e?.message ?? e);
        return {
          status: 'busy',
          busy: true,
          error: msg,
          manifest: null,
          issues: [{ code: 'initial_design_birth_busy', message: msg }],
        };
      }
      const msg = String(e?.message ?? e);
      const code = msg.includes('differs from the bound original requirement')
        ? 'initial_design_requirement_mismatch'
        : (e?.code ?? 'initial_design_error');
      return { ...failure('invalid', Object.assign(new Error(msg), { code })), busy: false, error: msg, manifest: null };
    }

    if (!manifest) {
      if (!runId) {
        return { status: 'none', busy: false, error: null, manifest: null, issues: [] };
      }
      const manifestPath = path.join(idParts.dir, 'goal-runs', runId, 'manifest.json');
      if (!fs.existsSync(manifestPath)) {
        const err = Object.assign(
          new Error(`run ${runId} manifest 不存在，无法作为 ${feature} 的 initial_design run`),
          { code: 'initial_design_run_missing' },
        );
        return { ...failure('invalid', err), busy: false, error: err.message, manifest: null };
      }
      try {
        const loaded = loadGoalRunManifestFromRun(native.root, runId, { feature, featuresDir: idParts.featuresDir });
        const err = !isInitialDesignManifest(loaded)
          ? Object.assign(new Error(`run ${runId} 是施工 run，不是 initial_design run`), { code: 'run_not_initial_design' })
          : Object.assign(new Error(`run ${runId} 无法作为 ${feature} 的 initial_design run`), { code: 'initial_design_run_invalid' });
        return { ...failure('invalid', err), busy: false, error: err.message, manifest: null };
      } catch (loadErr) {
        const msg = String(loadErr?.message ?? loadErr);
        const err = Object.assign(new Error(msg), { code: loadErr?.code ?? 'initial_design_run_invalid' });
        return { ...failure('invalid', err), busy: false, error: msg, manifest: null };
      }
    }

    return { status: 'ok', busy: false, error: null, manifest, issues: [] };
  } catch (e) {
    return { ...failure('invalid', e), busy: false, error: String(e?.message ?? e), manifest: null };
  }
}

/**
 * 将已找到（或待查找）的 parent `initial_design` run 投影为只读交付视图 `projectInitialDesignDelivery`。
 * 支持 `{ root/projectRoot, manifest }`、`{ root/projectRoot, feature, requirement?, runId? }` 与 `(projectRoot, optsOrManifest)`。
 */
export function projectInitialDesignDelivery(rootOrOpts, maybeOptsOrManifest = undefined) {
  const parsed = parseInitialDesignInput(rootOrOpts, maybeOptsOrManifest);
  if (!parsed.manifest) {
    const found = findInitialDesignRun(rootOrOpts, maybeOptsOrManifest);
    if (found.status !== 'ok' || !found.manifest) return { ...found, delivery: null };
    return projectInitialDesignDelivery({ projectRoot: parsed.projectRoot, manifest: found.manifest });
  }
  if (!parsed.projectRoot) {
    const err = Object.assign(new Error('projectInitialDesignDelivery 需要 projectRoot'), { code: 'invalid_args' });
    return { ...failure('invalid', err), error: err.message, manifest: null, delivery: null };
  }
  const native = loadNative(parsed.projectRoot);
  try {
    const { projectInitialDesignDelivery: nativeProject } = native.module('scripts/utils/initial-design-delivery.ts');
    const { isInitialDesignManifest } = native.module('scripts/utils/goal-manifest.ts');
    if (!isInitialDesignManifest(parsed.manifest)) {
      const err = Object.assign(new Error('提供的 manifest 不是 initial_design run manifest'), { code: 'run_not_initial_design' });
      return { ...failure('invalid', err), error: err.message, manifest: null, delivery: null };
    }
    const delivery = nativeProject({ projectRoot: native.root, frameworkRoot: native.frameworkRoot, manifest: parsed.manifest });
    return { status: 'ok', error: null, manifest: parsed.manifest, delivery, issues: [] };
  } catch (e) {
    return { ...failure('invalid', e), error: String(e?.message ?? e), manifest: parsed.manifest, delivery: null };
  }
}

/** 蓝图 CU 推进与活跃 run 只读判定：直接复用原生 `deriveChangeUnitReadySet` 与 `deriveChangeUnitProgressionDecision`，并补充 transfer / goal-runs 归属巡检，不静默吞错。 */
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
      dependency_ready: [],
      completion_by_id: {},
      active_runs: [],
      corrupt_runs: [],
      run_owners: {},
      transfers: {},
      ownership_issues: [],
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
    const { readFeatureFrozenScope, currentFeatureScopeTransfer } = native.module('scripts/utils/feature-execution-scope.ts');
    const { loadGoalRunManifestFromRun, isInitialDesignManifest } = native.module('scripts/utils/goal-manifest.ts');
    const { resolveEffectiveScopeSource, deliveryCycleView, supersededRunIds } = native.module('scripts/utils/goal-run-creation.ts');
    const { loadEventsJsonlStrict, filterAuthoritativeEvents, resolveEffectiveRunEnd } = native.module('scripts/utils/goal-runner-phase.ts');
    const { reduceRunState } = native.module('scripts/utils/run-state-reducer.ts');

    const readySet = deriveChangeUnitReadySet(native.root, blueprintId);
    const unitItems = Array.isArray(readySet.units) ? readySet.units : [];
    const unitArtifacts = unitItems.map(item => item.changeUnit ?? item);
    const runInsp = inspectActiveChangeUnitRuns(native.root, unitArtifacts);
    const decision = deriveChangeUnitProgressionDecision(readySet, runInsp);
    const prepEntry = evaluateDesignPreparationEntry(native.root, blueprintId);
    const completionById = {};
    for (const [k, v] of readySet.completionById?.entries?.() ?? []) completionById[k] = v;

    const activeRuns = [...(runInsp.active ?? [])];
    const activeByFeature = new Map(activeRuns.map(r => [r.featureId, r.runId]));
    const activePairs = new Set(activeRuns.map(r => `${r.featureId}\0${r.runId}`));
    const corruptRuns = [...(runInsp.corrupt ?? [])];
    const corruptPairs = new Set(corruptRuns.map(c => `${c.featureId}\0${c.runId}`));
    const addCorruptRun = (featureId, runId, reason) => {
      const pair = `${featureId}\0${runId}`;
      if (corruptPairs.has(pair)) return;
      corruptPairs.add(pair);
      corruptRuns.push({ featureId, runId, reason });
    };

    const runOwners = {};
    const transfers = {};
    const ownershipIssues = [];
    const ownerByFeature = new Map();

    for (const item of unitItems) {
      const u = item.changeUnit ?? item;
      const cuFid = completionById[u.change_unit_id]?.featureId ?? `${u.blueprint_id}--${u.change_unit_id}`;
      const comp = completionById[u.change_unit_id] ?? item.completion ?? null;
      const activeRunId = activeByFeature.get(cuFid) ?? null;

      let transfer = null;
      try {
        const frozenRecord = readFeatureFrozenScope(native.root, cuFid);
        const curTransfer = frozenRecord ? currentFeatureScopeTransfer(frozenRecord) : undefined;
        if (curTransfer) {
          transfer = {
            run_id: curTransfer.run_id,
            scope_fingerprint: curTransfer.scope_fingerprint,
            at: curTransfer.at ?? null,
            history_count: Array.isArray(frozenRecord.transfers) ? frozenRecord.transfers.length : 1,
          };
        }
      } catch (e) {
        ownershipIssues.push({
          feature_id: cuFid,
          change_unit_id: u.change_unit_id,
          kind: 'corrupt_feature_scope',
          run_id: null,
          message: String(e?.message ?? e),
        });
      }
      transfers[cuFid] = transfer;

      const corruptForCu = new Map(
        (runInsp.corrupt ?? []).filter(c => c.featureId === cuFid).map(c => [c.runId, c.reason]),
      );
      for (const [cRunId, cReason] of corruptForCu.entries()) {
        ownershipIssues.push({
          feature_id: cuFid,
          change_unit_id: u.change_unit_id,
          kind: 'corrupt_run',
          run_id: cRunId,
          message: cReason,
        });
      }

      const idParts = resolveIdentityParts(native, cuFid);
      const runsDir = path.join(idParts.dir, 'goal-runs');
      let retiredSet = new Set();
      try {
        retiredSet = supersededRunIds(deliveryCycleView(native.root, cuFid).siblings, false);
      } catch (e) {
        ownershipIssues.push({
          feature_id: cuFid,
          change_unit_id: u.change_unit_id,
          kind: 'superseded_lineage_error',
          run_id: null,
          message: String(e?.message ?? e),
        });
      }

      const inspectedRuns = [];
      if (fs.existsSync(runsDir)) {
        const runDirs = fs.readdirSync(runsDir, { withFileTypes: true })
          .filter(ent => ent.isDirectory() && !ent.name.startsWith('.'))
          .map(ent => ent.name)
          .sort((a, b) => a.localeCompare(b));
        for (const runId of runDirs) {
          const runDir = path.join(runsDir, runId);
          const manifestPath = path.join(runDir, 'manifest.json');
          if (!fs.existsSync(manifestPath)) continue;
          const isActive = activePairs.has(`${cuFid}\0${runId}`);
          const isRetired = retiredSet.has(runId);
          const isTransferred = transfer?.run_id === runId;
          let manifest;
          try {
            manifest = loadGoalRunManifestFromRun(native.root, runId, { feature: cuFid, featuresDir: idParts.featuresDir });
          } catch (e) {
            const msg = String(e?.message ?? e);
            addCorruptRun(cuFid, runId, msg);
            if (!corruptForCu.has(runId)) {
              ownershipIssues.push({
                feature_id: cuFid,
                change_unit_id: u.change_unit_id,
                kind: 'corrupt_manifest',
                run_id: runId,
                message: msg,
              });
            }
            inspectedRuns.push({
              run_id: runId,
              kind: 'corrupt',
              status: 'corrupt_manifest',
              end_status: null,
              run_disposition: null,
              active: isActive,
              retired: isRetired,
              transferred: isTransferred,
              error: msg,
            });
            continue;
          }

          const runKind = isInitialDesignManifest(manifest) ? 'initial_design' : 'construction';
          const strict = loadEventsJsonlStrict(path.join(runDir, 'events.jsonl'));
          const authEvents = filterAuthoritativeEvents(strict.events);
          const endEvent = resolveEffectiveRunEnd(authEvents);
          const stateProj = reduceRunState(authEvents);
          let runStatus;
          if (strict.corruptLines.length > 0) {
            runStatus = 'corrupt_events';
            if (!corruptForCu.has(runId)) {
              ownershipIssues.push({
                feature_id: cuFid,
                change_unit_id: u.change_unit_id,
                kind: 'corrupt_events',
                run_id: runId,
                message: `CU ${cuFid} run ${runId} events.jsonl 存在 ${strict.corruptLines.length} 条损坏记录`,
              });
            }
          } else if (isActive) {
            runStatus = 'active';
          } else if (isRetired) {
            runStatus = 'superseded';
          } else if (endEvent) {
            runStatus = ['COMPLETED', 'CHAIN_SLICE_COMPLETED'].includes(String(endEvent.status)) ? 'completed' : 'halted';
          } else if (strict.events.length === 0 && strict.missing) {
            runStatus = 'creation_incomplete';
          } else if (authEvents.length === 0) {
            runStatus = 'zero_event';
          } else {
            runStatus = 'unattached';
          }

          const reqFiles = Array.isArray(manifest.requirement_source_files) ? manifest.requirement_source_files.map(String).filter(Boolean) : [];
          inspectedRuns.push({
            run_id: runId,
            kind: runKind,
            status: runStatus,
            end_status: endEvent?.status ?? null,
            run_disposition: stateProj.run_disposition,
            active: isActive,
            retired: isRetired,
            transferred: isTransferred,
            adapter: typeof manifest.adapter === 'string' && manifest.adapter.trim() ? manifest.adapter.trim() : null,
            requirement_source_files: reqFiles,
            requirement: typeof manifest.requirement === 'string' && manifest.requirement.trim() ? manifest.requirement : null,
            authoritative_events: authEvents.length,
            raw_events: strict.events.length,
          });
        }
      }

      if (transfer) {
        try {
          resolveEffectiveScopeSource(native.root, cuFid, transfer.run_id);
        } catch (e) {
          ownershipIssues.push({
            feature_id: cuFid,
            change_unit_id: u.change_unit_id,
            kind: 'transfer_scope_invalid',
            run_id: transfer.run_id,
            message: String(e?.message ?? e),
          });
        }
        const tRun = inspectedRuns.find(r => r.run_id === transfer.run_id);
        if (!tRun) {
          if (!corruptForCu.has(transfer.run_id)) {
            ownershipIssues.push({
              feature_id: cuFid,
              change_unit_id: u.change_unit_id,
              kind: 'transfer_target_missing',
              run_id: transfer.run_id,
              message: `CU ${cuFid} 范围已转交给 run ${transfer.run_id}，但对应 manifest 不存在`,
            });
          }
        } else if (activeRunId && activeRunId !== transfer.run_id) {
          ownershipIssues.push({
            feature_id: cuFid,
            change_unit_id: u.change_unit_id,
            kind: 'transfer_active_mismatch',
            run_id: transfer.run_id,
            active_run_id: activeRunId,
            message: `CU ${cuFid} 范围转交给 ${transfer.run_id}，但 active_runs 指向 ${activeRunId}`,
          });
        } else if (!tRun.active) {
          const healthyCompleted = tRun.status === 'completed' && tRun.end_status === 'COMPLETED' && comp?.state === 'VALID';
          if (!healthyCompleted) {
            ownershipIssues.push({
              feature_id: cuFid,
              change_unit_id: u.change_unit_id,
              kind: `transferred_run_${tRun.status}`,
              run_id: transfer.run_id,
              run_status: tRun.status,
              end_status: tRun.end_status,
              run_disposition: tRun.run_disposition,
              message: `CU ${cuFid} 范围已转交 run ${transfer.run_id}（状态=${tRun.status}${tRun.end_status ? `/${tRun.end_status}` : ''}），不在 active_runs 中`,
            });
          }
        }
      }

      for (const r of inspectedRuns) {
        if (r.retired || r.active || r.kind !== 'construction' || r.run_id === transfer?.run_id) continue;
        if (r.status === 'halted' || r.status === 'zero_event' || r.status === 'creation_incomplete'
          || (r.status === 'completed' && comp?.state !== 'VALID')) {
          ownershipIssues.push({
            feature_id: cuFid,
            change_unit_id: u.change_unit_id,
            kind: `${r.status}_run_not_active`,
            run_id: r.run_id,
            run_status: r.status,
            end_status: r.end_status,
            run_disposition: r.run_disposition,
            message: `CU ${cuFid} 存在未入 active_runs 的 ${r.status} run ${r.run_id}${r.end_status ? `（${r.end_status}）` : ''}`,
          });
        }
      }

      const nonRetiredRuns = inspectedRuns.filter(r => !r.retired && r.kind === 'construction');
      const latestRun = nonRetiredRuns.at(-1) ?? inspectedRuns.at(-1) ?? null;
      const effectiveRunId = activeRunId ?? transfer?.run_id ?? latestRun?.run_id ?? null;
      const effectiveRun = effectiveRunId ? (inspectedRuns.find(r => r.run_id === effectiveRunId) ?? null) : null;
      const effectiveReqPath = effectiveRun?.requirement_source_files?.length === 1 ? effectiveRun.requirement_source_files[0] : null;
      const ownerInfo = {
        feature_id: cuFid,
        change_unit_id: u.change_unit_id,
        scope_transferred: Boolean(transfer),
        transferred_run_id: transfer?.run_id ?? null,
        active_run_id: activeRunId,
        effective_run_id: effectiveRunId,
        effective_adapter: effectiveRun?.adapter ?? null,
        effective_requirement_path: effectiveReqPath,
        effective_requirement: effectiveRun?.requirement ?? null,
        latest_run_id: latestRun?.run_id ?? null,
        latest_run_status: latestRun?.status ?? null,
        runs: inspectedRuns,
      };
      runOwners[cuFid] = ownerInfo;
      ownerByFeature.set(cuFid, ownerInfo);
    }

    const dependencyReady = (readySet.ready ?? []).map(u => {
      const cuFid = completionById[u.change_unit_id]?.featureId ?? `${u.blueprint_id}--${u.change_unit_id}`;
      const ownerInfo = ownerByFeature.get(cuFid);
      return {
        change_unit_id: u.change_unit_id,
        feature_id: cuFid,
        priority: u.priority,
        ...(ownerInfo?.transferred_run_id ? { transferred_run_id: ownerInfo.transferred_run_id } : {}),
        ...(ownerInfo?.effective_run_id ? { effective_run_id: ownerInfo.effective_run_id } : {}),
      };
    });
    const freeReady = dependencyReady.filter(item => {
      const ownerInfo = ownerByFeature.get(item.feature_id);
      return !ownerInfo?.scope_transferred && !ownerInfo?.effective_run_id;
    });

    return {
      status: 'ok',
      error: null,
      owner: null,
      blueprint: bpRead,
      units: unitItems.map(item => {
        const u = item.changeUnit ?? item;
        const cuFid = completionById[u.change_unit_id]?.featureId ?? `${u.blueprint_id}--${u.change_unit_id}`;
        const ownerInfo = ownerByFeature.get(cuFid) ?? null;
        return {
          change_unit_id: u.change_unit_id,
          blueprint_id: u.blueprint_id,
          priority: u.priority,
          feature_id: cuFid,
          design_refs: u.design_refs ?? [],
          dependencies: u.dependencies ?? [],
          ready: Boolean(item.ready),
          blockers: Array.isArray(item.blockers) ? item.blockers.map(b => ({
            id: b.id,
            message: b.message,
            legal: Boolean(b.legal),
          })) : [],
          transfer: transfers[cuFid] ?? null,
          run_owner: ownerInfo,
        };
      }),
      ready: freeReady,
      dependency_ready: dependencyReady,
      completion_by_id: completionById,
      active_runs: activeRuns,
      corrupt_runs: corruptRuns,
      run_owners: runOwners,
      transfers,
      ownership_issues: ownershipIssues,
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
    return {
      ...failure('invalid', e),
      error: String(e?.message ?? e),
      owner: 'design',
      blueprint: bpRead,
      units: [],
      ready: [],
      dependency_ready: [],
      completion_by_id: {},
      active_runs: [],
      corrupt_runs: [],
      run_owners: {},
      transfers: {},
      ownership_issues: [],
      all_completed: false,
      decision: null,
      prep_entry: null,
    };
  }
}

/**
 * 复用空链作用域只读校验：复用原生 `verifyReusedExecutionScope`；若空链范围显式请求了具体文档产物（如 `spec.md`、`plan.md`），同时核对磁盘原件与对应阶段签名闭环，防止未闭环即放行。
 * 支持已解析的未冻结 `scope` 对象与显式 `goalRunId`（带环境变量冲突守卫）。
 */
export function verifyReusedScope(projectRoot, feature, { goalRunId = undefined, scope = undefined } = {}) {
  const native = loadNative(projectRoot);
  try {
    const { goalRunId: selectedRunId, explicitGoalRunId } = resolveGoalRunId(goalRunId);
    const { resolveEffectiveScopeSource } = native.module('scripts/utils/goal-run-creation.ts');
    const { verifyReusedExecutionScope } = native.module('scripts/utils/verify-feature-completion.ts');

    let effectiveScope = null;
    let runId = selectedRunId ?? null;
    if (scope && typeof scope === 'object') {
      effectiveScope = scope;
    } else {
      const resolvedScope = resolveEffectiveScopeSource(native.root, feature, selectedRunId);
      if (!resolvedScope?.scope) {
        if (selectedRunId) {
          const idParts = resolveIdentityParts(native, feature);
          assertRunScopeOwnershipWhenUnresolved(native, feature, idParts.featuresDir, selectedRunId, Boolean(explicitGoalRunId));
        }
        return {
          status: 'not_frozen',
          complete: false,
          reasons: ['范围尚未冻结'],
          scope: null,
          run_id: resolvedScope?.run_id ?? selectedRunId ?? null,
        };
      }
      effectiveScope = resolvedScope.scope;
      runId = resolvedScope.run_id ?? selectedRunId ?? null;
    }

    const res = verifyReusedExecutionScope(native.root, feature, effectiveScope);
    const reasons = [...(res.reasons ?? [])];
    const chain = Array.isArray(effectiveScope.phase_chain) ? effectiveScope.phase_chain : [];
    const reqResults = Array.isArray(effectiveScope.requested_results) ? effectiveScope.requested_results : [];
    if (!chain.length && reqResults.length) {
      const { loadArtifactInventory } = native.module('scripts/utils/skill-contract.ts');
      const { loadPhaseEvidenceManifest, recomputePhaseEvidenceStaleness } = native.module('scripts/utils/phase-evidence-manifest.ts');
      const cfg = native.module('config.ts');
      const inventory = loadArtifactInventory(native.frameworkRoot);
      const invPaths = new Set();
      for (const entry of inventory.artifacts ?? []) {
        for (const p of entry.paths ?? []) invPaths.add(p);
      }
      const reqSet = new Set(reqResults.map(x => String(x ?? '').trim()).filter(Boolean));
      const ownerOfDoc = (docPath) => {
        if (docPath.startsWith('spec/') || docPath === 'acceptance.yaml') return 'spec';
        if (docPath.startsWith('plan/') || docPath === 'contracts.yaml' || docPath === 'use-cases.yaml') return 'plan';
        if (docPath.startsWith('review/')) return 'review';
        if (docPath.startsWith('ut/')) return 'ut';
        if (docPath.startsWith('testing/')) return 'testing';
        if (docPath.startsWith('coding/')) return 'coding';
        return null;
      };
      for (const invPath of invPaths) {
        const base = path.posix.basename(invPath);
        if (!reqSet.has(invPath) && !reqSet.has(base)) continue;
        // 明确请求具体清单文件时，必须磁盘存在且对应阶段签名闭环新鲜且包含该输出
        const resolved = cfg.resolveFeatureArtifact(native.root, feature, invPath);
        if (!resolved?.exists) {
          reasons.push(`显式请求的产物 ${invPath} 不存在于磁盘（${rel(native.root, resolved.actualPath)}）`);
          continue;
        }
        const owner = ownerOfDoc(invPath);
        if (!owner) continue;
        const loaded = loadPhaseEvidenceManifest(native.root, feature, owner);
        if (!loaded || !loaded.integrityOk) {
          reasons.push(`显式请求的产物 ${invPath} 缺少有效的 ${owner} 阶段签名闭环（phase-evidence-manifest.json）`);
          continue;
        }
        const stale = recomputePhaseEvidenceStaleness(
          native.root,
          feature,
          [owner],
          { frameworkRoot: native.frameworkRoot, ...(runId ? { runId } : {}) },
        )?.[0];
        if (!stale || stale.verdict !== 'fresh') {
          reasons.push(`显式请求的产物 ${invPath} 所属 ${owner} 阶段闭环未保鲜（verdict=${stale?.verdict ?? 'unknown'}）`);
          continue;
        }
        const targetRel = rel(native.root, resolved.actualPath);
        const outputs = Array.isArray(loaded.manifest?.outputs) ? loaded.manifest.outputs : [];
        const covered = outputs.some(o => o?.exists === true && (o.path === targetRel || o.path?.endsWith(`/${invPath}`)));
        if (!covered) {
          reasons.push(`显式请求的产物 ${invPath} 未被 ${owner} 阶段闭环证据收录`);
        }
      }
    }
    const reusedPhases = Array.isArray(effectiveScope.reused_phases) ? [...effectiveScope.reused_phases] : [];
    const reusedPhaseNames = reusedPhases
      .map(item => (typeof item === 'string' ? item : item?.phase))
      .filter(Boolean);
    return {
      status: 'ok',
      complete: Boolean(res.complete) && reasons.length === 0,
      reasons,
      completion_target: effectiveScope.completion_target ?? null,
      phase_chain: [...chain],
      reused_phases: reusedPhases,
      reused_phase_names: reusedPhaseNames,
      requested_results: [...reqResults],
      run_id: runId ?? null,
    };
  } catch (e) {
    return { ...failure('invalid', e), complete: false, reasons: [String(e?.message ?? e)] };
  }
}

/**
 * 判断候选或冻结绑定的需求文件是否等价于调用方声明的原需求路径（直接路径相等，或衍生 `cu-requirement.md` 的 `source_origin` / `story_path` 明确指向该原需求）。
 */
export function matchesRequirementPathAlias(projectRoot, boundRel, expectedRel) {
  if (!boundRel || !expectedRel) return false;
  const norm = p => path.posix.normalize(String(p).replace(/\\/g, '/').trim());
  const nBound = norm(boundRel);
  const nExp = norm(expectedRel);
  if (nBound === nExp) return true;
  try {
    const absBound = path.resolve(projectRoot, boundRel);
    if (fs.existsSync(absBound) && path.basename(absBound) === 'cu-requirement.md') {
      const txt = fs.readFileSync(absBound, 'utf8');
      const orig = /^\s*-\s*source_origin:\s*(.+)\s*$/m.exec(txt)?.[1]?.trim();
      const storyP = /^\s*-\s*story_path:\s*(.+)\s*$/m.exec(txt)?.[1]?.trim();
      if (orig && orig !== 'inline-user-request' && norm(orig) === nExp) return true;
      if (storyP && norm(storyP) === nExp) return true;
    }
  } catch {}
  return false;
}

/**
 * 只读检查 `<cu>/feature.yaml` 中的候选 `execution_scope`：区分「尚未准备」「已备好待冻结」「与当前授权/需求失配或含 unresolved」。
 * 严格只读，不修改磁盘、不自动冻结范围。
 */
export function inspectScopeCandidate(projectRoot, feature, {
  requirement = null,
  expectedRequirementPath = null,
  expectedPhases = null,
  expectedResults = null,
  completionTarget = null,
} = {}) {
  const native = loadNative(projectRoot);
  const empty = {
    status: 'ok',
    exists: false,
    valid: false,
    matches_authorization: false,
    unresolved: [],
    phase_chain: [],
    reused_phases: [],
    reused_phase_names: [],
    requested_phases: [],
    requested_results: [],
    completion_target: null,
    requirement_path: null,
    requirement: null,
    obligations: [],
    scope: null,
    mismatch_reasons: [],
  };
  const hasInlineReq = typeof requirement === 'string' && requirement.trim().length > 0;
  const hasExpectedPath = typeof expectedRequirementPath === 'string' && expectedRequirementPath.trim().length > 0;
  if (hasInlineReq && hasExpectedPath) {
    const msg = 'inspectScopeCandidate 的 requirement 与 expectedRequirementPath 互斥，不能同时非空';
    return {
      ...empty,
      status: 'invalid',
      issues: [{ code: 'requirement_conflict', message: msg }],
      mismatch_reasons: [msg],
    };
  }
  try {
    const { featureTrackDeclPath, resolveFeatureExecutionScope } = native.module('scripts/utils/feature-track.ts');
    const { resolveWorkflowSpec } = native.module('workflow-loader.ts');
    const { resolveRequirementInput } = native.module('scripts/utils/goal-manifest.ts');
    const { executionCompletionPhases } = native.module('scripts/utils/execution-scope.ts');
    const declPath = featureTrackDeclPath(native.root, feature);
    if (!fs.existsSync(declPath)) return empty;
    const raw = parseYaml(fs.readFileSync(declPath, 'utf8'));
    if (!raw || typeof raw !== 'object' || !raw.execution_scope) return empty;
    const reqSpec = raw.execution_scope.request ?? {};
    const binding = reqSpec.requirement_basis ?? null;
    const depInfo = binding ? inspectBindingDeps(native, binding, { resolveRel: true }) : { all: [], existing: [], missing: [], invalid: [] };
    const reqPath = depInfo.all.length === 1 ? depInfo.all[0] : null;
    const candReqPhases = Array.isArray(reqSpec.requested_phases) ? reqSpec.requested_phases.map(String) : [];
    const candReqResults = Array.isArray(reqSpec.requested_results) ? reqSpec.requested_results.map(String) : [];

    const mismatchReasons = [];
    if (depInfo.invalid.length) {
      mismatchReasons.push(`${rel(native.root, declPath)} 绑定的需求路径非法：${depInfo.invalid.map(i => `${i.path}（${i.error}）`).join(', ')}`);
    }
    if (depInfo.missing.length) {
      mismatchReasons.push(`${rel(native.root, declPath)} 绑定的需求文件不存在：${depInfo.missing.join(', ')}`);
    }

    let reqText;
    if (hasInlineReq) {
      reqText = resolveRequirementInput({ requirement, projectRoot: native.root }).text;
      if (depInfo.all.length > 0) {
        mismatchReasons.push(`${rel(native.root, declPath)} 绑定了需求文件 ${reqPath ?? depInfo.all.join(', ')}，与当前 inline requirement 不一致`);
      }
    } else {
      const existingBoundPath = depInfo.existing.length === 1 ? depInfo.existing[0] : null;
      const reqLookupPath = existingBoundPath || (!depInfo.missing.length && hasExpectedPath ? String(expectedRequirementPath) : null);
      if (reqLookupPath) {
        const lookupAbs = path.resolve(native.root, reqLookupPath);
        if (fs.existsSync(lookupAbs) && fs.statSync(lookupAbs).isFile()) {
          try {
            reqText = resolveRequirementInput({ requirementFile: reqLookupPath, projectRoot: native.root }).text;
          } catch (e) {
            mismatchReasons.push(`${rel(native.root, declPath)} 读取需求文件 ${reqLookupPath} 失败：${String(e?.message ?? e)}`);
          }
        } else if (hasExpectedPath) {
          mismatchReasons.push(`期望需求文件不存在：${reqLookupPath}`);
        }
      } else if (typeof reqSpec.requirement === 'string' && reqSpec.requirement.trim()) {
        reqText = reqSpec.requirement;
      }
    }

    let resolvedScope;
    try {
      const workflow = resolveWorkflowSpec(native.root, { frameworkRoot: native.frameworkRoot });
      resolvedScope = resolveFeatureExecutionScope(native.root, feature, workflow, native.frameworkRoot, reqText);
    } catch (e) {
      return {
        ...empty,
        exists: true,
        requested_phases: candReqPhases,
        requested_results: candReqResults,
        completion_target: reqSpec.completion_target ?? null,
        requirement_path: reqPath,
        requirement: reqText ?? null,
        mismatch_reasons: [...mismatchReasons, `${rel(native.root, declPath)} 候选作用域解析失败：${String(e?.message ?? e)}`],
      };
    }
    if (!resolvedScope) {
      return {
        ...empty,
        exists: true,
        requested_phases: candReqPhases,
        requested_results: candReqResults,
        requirement_path: reqPath,
        requirement: reqText ?? null,
        mismatch_reasons: [...mismatchReasons, `${rel(native.root, declPath)} 未生成有效 workflow 1.2 execution_scope`],
      };
    }
    const unresolved = Array.isArray(resolvedScope.unresolved) ? [...resolvedScope.unresolved] : [];
    if (unresolved.length) {
      for (const u of unresolved) {
        mismatchReasons.push(`${rel(native.root, declPath)} 存在未决义务 ${u.obligation_id}（owner=${u.owner}）：${u.reason}`);
      }
    }
    if (expectedRequirementPath && !matchesRequirementPathAlias(native.root, reqPath, expectedRequirementPath)) {
      mismatchReasons.push(`${rel(native.root, declPath)} 绑定需求为 ${reqPath ?? '缺失'}，与当前授权需求 ${expectedRequirementPath} 不一致`);
    }
    if (completionTarget && resolvedScope.completion_target !== completionTarget) {
      mismatchReasons.push(`${rel(native.root, declPath)} 的 completion_target=${resolvedScope.completion_target}，与当前授权 ${completionTarget} 不一致`);
    }
    if (Array.isArray(expectedPhases) && expectedPhases.length) {
      const missingPhases = expectedPhases.filter(p => !candReqPhases.includes(p));
      if (missingPhases.length) {
        mismatchReasons.push(`${rel(native.root, declPath)} 缺少授权阶段：${missingPhases.join(', ')}`);
      }
      if ((completionTarget ?? resolvedScope.completion_target) === 'request') {
        const extraPhases = candReqPhases.filter(p => !expectedPhases.includes(p));
        if (extraPhases.length) {
          mismatchReasons.push(`${rel(native.root, declPath)} 包含未获授权阶段：${extraPhases.join(', ')}`);
        }
      }
    }
    if ((completionTarget ?? resolvedScope.completion_target) === 'request' && Array.isArray(expectedResults) && expectedResults.length) {
      const missingRes = expectedResults.filter(r => !candReqResults.includes(r));
      if (missingRes.length) {
        mismatchReasons.push(`${rel(native.root, declPath)} 缺少授权请求结果：${missingRes.join(', ')}`);
      }
    }
    const reusedPhases = Array.isArray(resolvedScope.reused_phases)
      ? resolvedScope.reused_phases.map(r => (r && typeof r === 'object'
        ? {
            phase: r.phase,
            obligation_ids: Array.isArray(r.obligation_ids) ? [...r.obligation_ids] : [],
            evidence_refs: Array.isArray(r.evidence_refs) ? [...r.evidence_refs] : [],
          }
        : r))
      : [];
    const reusedPhaseNames = reusedPhases
      .map(r => (typeof r === 'string' ? r : r?.phase))
      .filter(Boolean);
    return {
      status: 'ok',
      exists: true,
      valid: true,
      matches_authorization: mismatchReasons.length === 0,
      unresolved,
      phase_chain: Array.isArray(resolvedScope.phase_chain) ? [...resolvedScope.phase_chain] : [],
      reused_phases: reusedPhases,
      reused_phase_names: reusedPhaseNames,
      completion_phases: executionCompletionPhases(resolvedScope),
      requested_phases: candReqPhases,
      requested_results: Array.isArray(resolvedScope.requested_results) ? [...resolvedScope.requested_results] : [],
      completion_target: resolvedScope.completion_target ?? null,
      requirement_path: reqPath,
      requirement: reqText ?? null,
      obligations: Array.isArray(resolvedScope.obligations) ? [...resolvedScope.obligations] : [],
      scope: resolvedScope,
      mismatch_reasons: mismatchReasons,
    };
  } catch (e) {
    return { ...empty, ...failure('invalid', e), mismatch_reasons: [String(e?.message ?? e)] };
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

function inspectBindingDeps(native, binding, { resolveRel = false } = {}) {
  if (!binding || !Array.isArray(binding.dependencies)) {
    return { all: [], existing: [], missing: [], invalid: [] };
  }
  const { inferLegacyProjectRoot, resolveDependencyPath } = native.module('scripts/utils/project-relative-path.ts');
  const legacyRoot = inferLegacyProjectRoot(native.root, binding);
  const all = [];
  const existing = [];
  const missing = [];
  const invalid = [];
  for (const dep of binding.dependencies) {
    if (!dep?.path || dep.exists === false) continue;
    try {
      const abs = resolveDependencyPath(native.root, dep.path, legacyRoot);
      const formatted = resolveRel ? rel(native.root, abs) : abs;
      all.push(formatted);
      if (fs.existsSync(abs) && fs.statSync(abs).isFile()) {
        existing.push(formatted);
      } else {
        missing.push(formatted);
      }
    } catch (e) {
      invalid.push({ path: String(dep.path), error: String(e?.message ?? e) });
    }
  }
  return { all, existing, missing, invalid };
}

function bindingDepFiles(native, binding, { resolveRel = false } = {}) {
  return inspectBindingDeps(native, binding, { resolveRel }).all;
}

/**
 * 无 run 的 spec 按原生恢复原始需求正文：范围里已经绑定唯一存在文件就直接读，
 * 绑定文件缺失/路径非法单独报错不与 inline 混为一谈；inline 或旧候选没存正文时用调用方给的原文；
 * 两种都按冻结绑定核一遍，来源变了照原生报 stale。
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
    const depInfo = inspectBindingDeps(native, binding);
    if (depInfo.invalid.length) {
      throw Object.assign(
        new Error(`范围绑定的需求来源路径非法：${depInfo.invalid.map(i => `${i.path}（${i.error}）`).join('、')}`),
        { code: 'requirement_bound_file_invalid' },
      );
    }
    if (depInfo.missing.length) {
      throw Object.assign(
        new Error(`范围绑定的需求来源文件不存在或不可读：${depInfo.missing.map(p => rel(native.root, p)).join('、')}`),
        { code: 'requirement_bound_file_missing' },
      );
    }
    if (depInfo.existing.length !== 1) throw requirementGap('范围候选没有保存可恢复的需求来源文件（inline 或旧候选）：调用方用 --requirement-file 或 --requirement 给出原始需求正文');
    requirement = resolveRequirementInput({ requirementFile: depInfo.existing[0], projectRoot: native.root });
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
 * integrity_errors、propagated_from）。支持显式 `goalRunId` 与 `MAISON_GOAL_RUN_ID` 冲突守卫并透传 `runId`。
 */
export function phaseEvidence(projectRoot, feature, chain, { goalRunId = undefined } = {}) {
  const native = loadNative(projectRoot);
  try {
    const { goalRunId: selectedRunId } = resolveGoalRunId(goalRunId);
    const results = native.module('scripts/utils/phase-evidence-manifest.ts')
      .recomputePhaseEvidenceStaleness(
        native.root,
        feature,
        chain,
        { frameworkRoot: native.frameworkRoot, ...(selectedRunId ? { runId: selectedRunId } : {}) },
      );
    return { status: 'ok', results, issues: [] };
  } catch (e) {
    return failure('invalid', e);
  }
}

/**
 * Feature 此刻的当前处置（只读）：通过 `resolveEffectiveScopeSource` 解析生效作用域与 run_id 后调用原生
 * `readCurrentDispositionInput`，保证 request-only / frozen 范围按实际端点与 scope 检查处置，不静默吞归属/转交/损坏异常，不写任何文件。
 */
export function currentDisposition(projectRoot, feature, chain, { goalRunId = undefined } = {}) {
  const native = loadNative(projectRoot);
  try {
    const { goalRunId: selectedRunId, explicitGoalRunId } = resolveGoalRunId(goalRunId);
    const resolvedScope = native.module('scripts/utils/goal-run-creation.ts')
      .resolveEffectiveScopeSource(native.root, feature, selectedRunId);
    if (selectedRunId && !resolvedScope) {
      const idParts = resolveIdentityParts(native, feature);
      assertRunScopeOwnershipWhenUnresolved(native, feature, idParts.featuresDir, selectedRunId, Boolean(explicitGoalRunId));
    }
    const input = native.module('scripts/utils/verify-feature-completion.ts')
      .readCurrentDispositionInput({
        projectRoot: native.root,
        frameworkRoot: native.frameworkRoot,
        feature,
        chain,
        ...(resolvedScope?.scope ? { executionScope: resolvedScope.scope } : {}),
        ...(resolvedScope?.run_id ? { runId: resolvedScope.run_id } : (selectedRunId ? { runId: selectedRunId } : {})),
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
 * 只读读取单阶段当前实际产物/审查/闭环状态与已配置 adapter，供 `next`/`dispatch` 决定精确下一步公开命令行。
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
    return { summary_verdict: null, has_verifier_request: false, verifier_ok: false, verifier_verdict: null, closure_committed: false, adapter };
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
    closure_committed: Boolean(summary?.closure || fs.existsSync(path.join(dir.dir, 'phase-evidence-manifest.json'))),
    adapter,
  };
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
  const own = adopted.requirements.find(r => r.requirement === feature) ?? null;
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
  (blueprint?.discovery?.facts ?? []).forEach((f, i) => prov(support, f, `discovery.facts[${f?.fact_id ?? i}]`));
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
    if (isImage(group) && !ownImage(group)) {
      if (!leaves.has(file)) leaves.set(file, leaf(group));
      return null;
    }
    const named = String(r.provenance?.source_revision ?? '');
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
/** 读取当前项目生效的原生 agent_adapter（local / framework.config.json / framework 默认值；无配置返回 adapter: null）。 */
export function resolveConfiguredAdapter(projectRoot) {
  const native = loadNative(projectRoot);
  try {
    const cfgMod = native.module('config.ts');
    const localMod = native.module('scripts/utils/framework-local-config.ts');
    const loadedCfg = cfgMod.loadFrameworkConfig(native.root);
    const local = typeof localMod.loadLocalConfig === 'function' ? localMod.loadLocalConfig(native.root) : null;
    const rawCfgPath = path.join(native.root, 'framework.config.json');
    const rawProject = fs.existsSync(rawCfgPath) ? JSON.parse(fs.readFileSync(rawCfgPath, 'utf8')) : null;
    if (typeof localMod.resolveAgentAdapterSource === 'function') {
      const res = localMod.resolveAgentAdapterSource(native.root, rawProject, local, String(loadedCfg?.agent_adapter ?? '').trim());
      const name = typeof res?.agent_adapter === 'string' ? res.agent_adapter.trim() : '';
      if (name) return { adapter: name, source: res.source ?? 'config' };
    }
    const fallbackName = String(local?.agent_adapter ?? loadedCfg?.agent_adapter ?? '').trim();
    return fallbackName ? { adapter: fallbackName, source: 'config' } : { adapter: null, source: 'none' };
  } catch {
    return { adapter: null, source: 'error' };
  }
}

export function clearFeatureCache(projectRoot = undefined, feature = undefined) {
  if (projectRoot === undefined || projectRoot === null || String(projectRoot).trim() === '') {
    features.clear();
    return;
  }
  const rootPrefix = `${path.resolve(String(projectRoot))}\0`;
  const prefix = feature !== undefined && feature !== null && String(feature).trim() !== ''
    ? `${rootPrefix}${feature}\0`
    : rootPrefix;
  for (const k of [...features.keys()]) {
    if (k.startsWith(prefix)) features.delete(k);
  }
}

export function readFeature(projectRoot, feature, phase, supplied = {}) {
  const sup = supplied && typeof supplied === 'object' ? supplied : {};
  let runCtx;
  try {
    runCtx = resolveGoalRunId(sup.goalRunId);
  } catch (e) {
    return {
      ...failure('invalid', e),
      feature,
      phase,
      required_outputs: null,
      required_outputs_reason: `未取得：${e?.message ?? e}`,
    };
  }
  // 同一次任务里同一个 Feature 同一阶段同一 run 只解析一次：几个消费者各跑一遍原生解析器，得到的也是同一份
  const baseKey = sup.requirement === undefined && sup.requirementFile === undefined
    ? `${path.resolve(projectRoot)}\0${feature}\0${phase}`
    : null;
  const key = baseKey ? `${baseKey}::run=${runCtx.goalRunId || ''}` : null;
  if (key && features.has(key)) return features.get(key);
  const out = resolveFeature(projectRoot, feature, phase, sup, runCtx);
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
      const { loadGoalRunManifestFromRun } = native.module('scripts/utils/goal-manifest.ts');
      const m = loadGoalRunManifestFromRun(native.root, runId, { feature, featuresDir });
      const hits = (Array.isArray(m?.requirement_source_files) ? m.requirement_source_files : [])
        .map(f => {
          try {
            return validateProjectRelativePath(native.root, String(f), 'requirement_source_files');
          } catch { return null; }
        }).filter(Boolean);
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

function resolveFeature(projectRoot, feature, phase, supplied, runCtx = undefined) {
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
  let resolvedRun;
  try {
    resolvedRun = runCtx ?? resolveGoalRunId(supplied?.goalRunId);
  } catch (e) {
    return { ...out, ...failure('invalid', e), required_outputs: null, required_outputs_reason: `未取得：${e?.message ?? e}` };
  }
  const { goalRunId, explicitGoalRunId } = resolvedRun;
  if (goalRunId && (supplied.requirement !== undefined || supplied.requirementFile !== undefined)) {
    return { ...out, status: 'invalid', required_outputs_reason: '未取得：run 需求覆盖冲突',
      issues: [{ code: 'requirement_override', message: `run ${goalRunId} 的需求以冻结 manifest 为准，不收调用方给的需求` }] };
  }
  try {
    const { resolveEffectiveScopeSource } = native.module('scripts/utils/goal-run-creation.ts');
    const { SpecLoader } = native.module('scripts/utils/spec-loader.ts');
    const resolvedScope = resolveEffectiveScopeSource(native.root, feature, goalRunId);
    if (goalRunId && !resolvedScope) {
      assertRunScopeOwnershipWhenUnresolved(native, feature, featuresDir, goalRunId, Boolean(explicitGoalRunId));
    }
    out.requirement_path = boundRequirementPath(native, feature, resolvedScope, goalRunId, featuresDir, supplied);
    if (!resolvedScope) {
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
      if (!['acceptance', 'contracts', 'use_cases'].includes(name)) continue;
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
      + ' | --action feature --feature <id> --phase <阶段> [--goal-run-id <run>] [--requirement-file <文件> | --requirement <原文>]'
      + ' | --action sources（stdin 给来源物化 JSON）'
      + ' | --action feedback --blueprint <id> [--questioning-candidate <第7块给的工程相对 candidate.yaml>]（stdin 给设计评审反馈 JSON）'
      + ' | --action feedback-related --blueprint <id> --ref <反馈文件>（stdin 给 feedback_id 列表）'
      + ' | --action feature-identity --feature <逻辑 id> [--report-phases <阶段,阶段>]'
      + ' | --action phase-evidence --feature <逻辑 id> --phases <有序阶段,阶段> [--goal-run-id <run>]'
      + ' | --action disposition --feature <逻辑 id> --phases <有序阶段,阶段> [--goal-run-id <run>]'
      + ' | --action story-review-visual --feature <逻辑需求 id>'
      + ' | --action change-unit-revise --blueprint <id>（stdin 给 revisions 数组）';
    const ACTIONS = ['blueprint', 'feature', 'sources', 'feedback', 'feedback-related',
      'feature-identity', 'phase-evidence', 'disposition', 'story-review-visual', 'change-unit-revise'];
    if (!root || !ACTIONS.includes(action)) throw new Error(usage);
    if (action === 'change-unit-revise' && !opt('--blueprint')) throw new Error(usage);
    if (['feature-identity', 'phase-evidence', 'disposition', 'story-review-visual'].includes(action) && !opt('--feature')) throw new Error(usage);
    if (['phase-evidence', 'disposition'].includes(action) && !String(opt('--phases') ?? '').trim()) throw new Error(usage);
    if (['feedback', 'feedback-related'].includes(action) && !opt('--blueprint')) throw new Error(usage);
    if (action === 'feedback-related' && !opt('--ref')) throw new Error(usage);
    if (action === 'blueprint' && (!opt('--blueprint') || !['draft', 'delivery'].includes(opt('--purpose') ?? 'draft'))) throw new Error(usage);
    if (action === 'feature' && (!opt('--feature') || !opt('--phase'))) throw new Error(usage);
    const summary = argv.includes('--summary');
    if (summary && action !== 'blueprint') throw new Error(usage);
    const phases = opt('--report-phases') === undefined ? null : [...new Set(opt('--report-phases').split(',').map(s => s.trim()).filter(Boolean))];
    if (phases && (!['blueprint', 'feature-identity'].includes(action) || !phases.length)) throw new Error(usage);
    const goalRunId = opt('--goal-run-id');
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
                : action === 'phase-evidence' ? phaseEvidence(root, opt('--feature'), opt('--phases').split(',').map(s => s.trim()).filter(Boolean), { goalRunId })
                : action === 'disposition' ? currentDisposition(root, opt('--feature'), opt('--phases').split(',').map(s => s.trim()).filter(Boolean), { goalRunId })
                  : action === 'change-unit-revise' ? changeUnitRevise(root, opt('--blueprint'), doc)
          : readFeature(root, opt('--feature'), opt('--phase'), { requirement: opt('--requirement'), requirementFile: opt('--requirement-file'), goalRunId });
    const { blueprint, ...status } = out;
    process.stdout.write(`${JSON.stringify(summary ? status : out, null, 1)}\n`);
    process.exitCode = out.status === 'ok' ? 0 : 1;
  } catch (e) {
    process.stderr.write(`[framework-access] ${e?.message ?? e}\n`);
    process.exitCode = 2;
  }
}
