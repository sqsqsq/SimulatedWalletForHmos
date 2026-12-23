import { validateProjectRelativePath } from './project-relative-path';
// ============================================================================
// correction-commands.ts — 修正路由命令实现（C5-min correction-routing，plan d4a7c1e8；
// plan 07a41ec6 T1 删除 --correction-check 与 touched_layers 对账）
// ============================================================================
// harness-runner 派发：
//   --correction-init   ：归属 + 三问分层；feature 归属只打印责任阶段与重验提示（不写状态，
//                         重验用 --revalidate）；no-feature 写 .current-correction.json 供 adhoc
//   --adhoc-correction  ：no-feature 载体（compile + lint + 架构规则 + catalog
//                         反查 touched modules；报告落 reports/_adhoc/<ts>/）
// 验证转嫁禁令：revalidate 触及 testing/verification 而宿主无 device 能力 →
// BLOCKER FAIL（failure_kind: verification_evidence_gap；goal 侧独立 halt 分类，
// 不计 no_progress）。

import * as fs from 'fs';
import * as path from 'path';
import * as YAML from 'yaml';
import {
  ARCHITECTURE_UNCONFIGURED,
  featureDir,
  featurePhaseReportsDir,
  loadArchitectureDsl,
  loadFrameworkConfig,
  resolveReceiptFilePath,
  statefilePath,
} from '../../config';
import { resolveWorkflowSpec } from '../../workflow-loader';
import { loadResolvedProfile, loadPhaseRuleWithOverlays } from '../../profile-loader';
import { SpecLoader } from './spec-loader';
import { judgeArchitecture } from './architecture-checks';
import { CHECK_NOT_APPLICABLE_MARKER, type CheckContext, type CheckResult } from './types';
import { isCapabilitySkipped } from '../../capability-registry';
import { tryLoadProfileCodingHost } from '../../profile-host-loader';
import { diffChangedFilesWithStatus } from './git-diff';
import { isProgramSource, isWithin, readProjectStructure } from './project-structure';
import { loadCatalog } from './catalog-parser';
import {
  classifyCorrection,
  resolveCorrectionCategory,
  resolveCorrectionTarget,
  touchedCategories,
  type CorrectionAnswers,
  type RevalidateEntry,
} from './correction-routing';
import {
  assessCorrectionStaleness,
  buildCorrectionState,
  readCorrectionState,
  resolveBaseCommit,
  resolveCurrentSessionSignal,
  writeCorrectionState,
} from './correction-state';
import { inferRepoLayout } from '../../repo-layout';
import { loadFeatureTrackDecl, appendFeatureCorrectionHistory } from './feature-track';
import { loadEffectiveExecutionScope } from './goal-run-creation';
import {
  resolveEnforcementTier,
  resolveFeatureTrack,
  workflowFeaturePhases,
  type AdapterEnforcementManifest,
} from './runtime-policy';
import { isGoalOrchestrationEnv, resolveHarnessDiffBaseRef } from './phase-state';
import { isBlockingCheck, isRequiredCheckGap } from './check-disposition';
import { resolveVerdictFromChecks } from './report-generator';
import { standaloneReportDir } from './standalone-report-dir';
import { readWorkUnitCompletion } from './work-unit-completion';

// --------------------------------------------------------------------------
// 公共装配
// --------------------------------------------------------------------------

function readAdapterManifest(frameworkRoot: string, adapter: string): AdapterEnforcementManifest | null {
  try {
    const abs = path.join(frameworkRoot, 'agents', adapter, 'adapter.yaml');
    if (!fs.existsSync(abs)) return null;
    const doc = YAML.parse(fs.readFileSync(abs, 'utf-8')) as Record<string, unknown> | null;
    if (!doc || typeof doc !== 'object') return null;
    return { settings_file: doc.settings_file, hooks: doc.hooks };
  } catch {
    return null;
  }
}

function readActiveStateFeature(projectRoot: string): string | null {
  try {
    const abs = statefilePath(projectRoot);
    if (!fs.existsSync(abs)) return null;
    const raw = JSON.parse(fs.readFileSync(abs, 'utf-8')) as { feature?: unknown };
    return typeof raw.feature === 'string' && raw.feature.trim() ? raw.feature : null;
  } catch {
    return null;
  }
}

/**
 * 已闭环 phase 集（track-aware，cursor 批次 2 review P1）：
 *   - full：receipt 文件存在（§5.1 闭环判据的确定性侧）；
 *     以 exit/change 脚本报告为过渡闭环判据；供修正路由的 revalidate 提示使用，
 *     C2 verification-matrix 统一 policy 后收敛为 receipt∨policy 判定。
 */
export function closedPhasesFor(
  projectRoot: string,
  feature: string,
  phases: readonly string[],
  track: 'full',
  frameworkRoot?: string,
): string[] {
  return phases.filter((p) => {
    try {
      if (fs.existsSync(resolveReceiptFilePath(projectRoot, feature, p).path)) return true;
      return false;
    } catch {
      return false;
    }
  });
}

// --------------------------------------------------------------------------
// --correction-init
// --------------------------------------------------------------------------

export interface CorrectionInitOpts {
  requestedFeature?: string;
  answers: CorrectionAnswers;
  requestText: string;
  frameworkRoot: string;
}

export function runCorrectionInit(projectRoot: string, opts: CorrectionInitOpts): number {
  const target = resolveCorrectionTarget({
    requestedFeature: opts.requestedFeature ?? null,
    activeStateFeature: readActiveStateFeature(projectRoot),
    featureDirExists: (f) => {
      try {
        return fs.existsSync(featureDir(projectRoot, f));
      } catch {
        return false;
      }
    },
    hasTrustedCompletion: (feature) => {
      try {
        return readWorkUnitCompletion(projectRoot, feature)?.completionEligible === true;
      } catch {
        return false; // 无可信完成记录（含旧 receipt-only Feature）维持既有归属。
      }
    },
  });

  if (target.kind === 'ask_user') {
    console.error(`❌ correction-init: 归属不明 —— ${target.reason}`);
    return 1;
  }

  const fw = loadFrameworkConfig(projectRoot);
  const adapter = typeof fw.agent_adapter === 'string' ? fw.agent_adapter : '';
  const mode = isGoalOrchestrationEnv() ? 'goal' : 'interactive';
  const tier = resolveEnforcementTier(
    adapter ? readAdapterManifest(opts.frameworkRoot, adapter) : null,
    { mode },
  );

  if (target.kind === 'feature') {
    // plan 07a41ec6 T1：feature 修正不写状态、无收口命令——三问只用于归责与重验提示，
    // 重验由 --revalidate 只跑脚本门禁；修正历史仍记进 feature.yaml（可追溯性，非契约）。
    let routing: FeatureCorrectionRouting;
    try { routing = resolveFeatureCorrectionRouting(projectRoot, target.feature, opts.answers, opts.frameworkRoot); }
    catch (error) { console.error(`correction-init: ${(error as Error).message}`); return 1; }
    appendFeatureCorrectionHistory(projectRoot, target.feature, {
      at: new Date().toISOString(),
      type: 'correction',
      root_layer: routing.root_layer,
      touched_layers: routing.touched_layers,
    });
    console.log('✅ correction-init: 已按修正三问路由责任阶段（feature 修正不写状态、无收口命令）');
    console.log(`   归属: ${target.feature}`);
    console.log(`   root_layer: ${routing.root_layer} | touched: ${routing.touched_layers.join(', ')}`);
    console.log(`   revalidate: ${routing.revalidate.map((r) => r.phase).join(' → ') || '(无已闭环下游)'}`);
    console.log(`   enforcement_tier: ${tier}（只描述阶段闭环的物理拦截，与修正无关）`);
    // D0.3 裁决（批次 2）：修正命令**不**产出范围修订输入——它没有新来源事实，runtime 的
    // 「修订必须由新事实驱动」判据会拒绝它。责任阶段在本 run 有效范围外时，只说清事实与两条
    // 合法入口；**不再打印通用 --revalidate 指引**——那条指向的正是一个本 run 到不了的阶段。
    if (routing.in_scope) {
      console.log(`   实施后：npx ts-node harness-runner.ts --revalidate --feature ${target.feature} --from ${routing.root_layer}`);
    } else {
      console.log(`   ⤴ 责任阶段 ${routing.root_layer} 不在本 run 的有效范围内（本 run 不会自动回到它）。两条合法入口：`);
      console.log(`      (a) 若这次修正暴露的是设计/验收缺口：由责任阶段的真实 checker 产出候选，经既有归属链在**本 run 内**追加范围修订；`);
      console.log(`      (b) 若是用户改需求：走既有 correction / successor 签发新 run（D2.5 保留的显式路径）。`);
    }
    return 0;
  }

  // no-feature：无 workflow 投影，层即类别；载体为 --adhoc-correction，需要 base_commit 状态。
  const baseCommit = resolveBaseCommit(projectRoot) ?? 'unavailable';
  const rootLayer = resolveCorrectionCategory(opts.answers);
  const touched = touchedCategories(opts.answers);
  const revalidate: RevalidateEntry[] = [{ phase: 'adhoc', status: 'pending' }];
  const state = buildCorrectionState({
    feature: null,
    root_layer: rootLayer,
    touched_layers: touched,
    revalidate,
    session_id: resolveCurrentSessionSignal(projectRoot),
    base_commit: baseCommit,
    request_text: opts.requestText,
    enforcement_tier: tier,
  });
  const requestedPaths = opts.requestText.match(/`[^`]+`|[^\s，。；、：<>(){}"']+/g) ?? [];
  const targetFiles = [...new Set(requestedPaths.flatMap(item => {
    const file = item.replace(/^`|`$/g, '').replace(/\\/g, '/').trim();
    if (!file.includes('/') || !path.posix.extname(file)) return [];
    try { return [validateProjectRelativePath(projectRoot, file, 'correction target')]; }
    catch { return []; }
  }))];
  if (targetFiles.length) state.target_files = targetFiles;
  const abs = writeCorrectionState(projectRoot, state);
  console.log('✅ correction-init: 已写入 no-feature 修正状态（供 --adhoc-correction 读取 base_commit）');
  console.log(`   state: ${path.relative(projectRoot, abs).replace(/\\/g, '/')}`);
  console.log(`   root_layer: ${rootLayer} | touched: ${touched.join(', ')}`);
  console.log('   实施后跑 --adhoc-correction（报告落 reports/_adhoc/<ts>/）。');
  return 0;
}

export interface FeatureCorrectionRouting {
  feature: string;
  root_layer: string;
  touched_layers: string[];
  revalidate: RevalidateEntry[];
  /** D0.3：责任阶段是否在本 run 的**有效范围**内（无 run / 无范围时为 true，行为不变）。 */
  in_scope: boolean;
}

/** feature 修正的责任阶段路由（不写任何状态；供 --correction-init 打印与单测）。 */
export function resolveFeatureCorrectionRouting(
  projectRoot: string,
  feature: string,
  answers: CorrectionAnswers,
  frameworkRoot?: string,
  /** 本 run 身份（缺省取 MAISON_GOAL_RUN_ID）：有 run 才谈得上「范围外」。 */
  runId?: string,
): FeatureCorrectionRouting {
  const fw = loadFrameworkConfig(projectRoot);
  const spec = resolveWorkflowSpec(projectRoot, { config: fw, frameworkRoot });
  const effectiveRunId = runId ?? process.env.MAISON_GOAL_RUN_ID?.trim();
  const track = resolveFeatureTrack(loadFeatureTrackDecl(projectRoot, feature, effectiveRunId));
  const closed = closedPhasesFor(projectRoot, feature, workflowFeaturePhases(spec, track), track, frameworkRoot);
  const scope = loadEffectiveExecutionScope(projectRoot, feature, effectiveRunId);
  const cls = classifyCorrection({ answers, spec, track, closedPhases: closed, context: { projectRoot, feature,
    frameworkRoot: frameworkRoot ?? inferRepoLayout(projectRoot).frameworkRoot, runId: effectiveRunId, workflow: spec, executionScope: scope } });
  const base = { feature, root_layer: cls.root_layer, touched_layers: cls.touched_layers, revalidate: cls.revalidate };
  // 责任阶段落在**有效范围**之外时只如实呈现（见上：不产提议、不落 backtrack_target_absent）。
  if (!effectiveRunId) return { ...base, in_scope: true };
  if (!scope) return { ...base, in_scope: true };
  const executable = new Set([...scope.phase_chain, ...scope.reused_phases.map(reuse => reuse.phase)]);
  if (executable.has(cls.root_layer)) return { ...base, in_scope: true };
  return { ...base, in_scope: false };
}

export function adhocReportsRoot(projectRoot: string): string {
  return path.join(projectRoot, 'doc', 'reports', '_adhoc');
}

// --------------------------------------------------------------------------
// --adhoc-correction
// --------------------------------------------------------------------------

function reverseLookupTouchedModules(projectRoot: string, changedFiles: string[]): {
  touched: string[];
  unattributed: string[];
  matched: string[];
} {
  const catalog = loadCatalog(projectRoot);
  const structure = readProjectStructure(projectRoot);
  const cards = new Map((catalog.ok ? catalog.catalog.modules : []).map(card => [structure.locate(card.name), card.name] as const)
    .flatMap(([found, name]) => found.length === 1 ? [[found[0], name] as const] : []));
  const touched = new Set<string>();
  const matched: string[] = [];
  const unattributed: string[] = [];
  for (const file of changedFiles) {
    if (!structure.sourceRoots.some(root => isWithin(file, root))) continue;
    const name = cards.get(structure.ownerOf(file)?.package_path ?? '');
    if (name) {
      touched.add(name);
      matched.push(file);
    } else unattributed.push(file);
  }
  return { touched: [...touched].sort(), unattributed, matched };
}

function buildAdhocCheckContext(
  projectRoot: string,
  harnessRoot: string,
  frameworkRoot: string,
): CheckContext {
  const fw = loadFrameworkConfig(projectRoot);
  const specLoader = new SpecLoader(projectRoot, undefined, undefined, frameworkRoot);
  let phaseRule = specLoader.loadPhaseRule('coding');
  const resolvedProfile = loadResolvedProfile(projectRoot, fw);
  phaseRule = loadPhaseRuleWithOverlays('coding', phaseRule, resolvedProfile);
  const layout = inferRepoLayout(frameworkRoot);
  return {
    phase: 'coding',
    feature: '_adhoc',
    projectRoot,
    phaseRule,
    featureSpec: { feature: '_adhoc' },
    docsCommitted: fw.paths.docs_committed ?? false,
    skipVisualHandoff: true,
    resolvedProfile,
    frameworkRoot,
    frameworkRel: layout.frameworkRel,
    harnessRoot,
    layoutKind: layout.kind,
  } as CheckContext;
}

const VERIFICATION_CATEGORIES = new Set(['verification', 'ut', 'testing']);

export async function runAdhocCorrection(
  projectRoot: string,
  harnessRoot: string,
  frameworkRoot: string,
): Promise<number> {
  const state = readCorrectionState(projectRoot);
  if (!state) {
    console.error('❌ adhoc-correction: 无有效 .current-correction.json —— 请先 --correction-init（no-feature 归属）');
    return 1;
  }
  if (state.feature) {
    console.error(
      `❌ adhoc-correction: 当前修正归属 feature "${state.feature}"，应重跑该 feature 的 revalidate phase（--adhoc-correction 仅承载 no-feature 修正）`,
    );
    return 1;
  }
  const staleness = assessCorrectionStaleness(state, {
    currentSessionId: resolveCurrentSessionSignal(projectRoot),
  });
  if (staleness.stale) {
    console.error(`❌ adhoc-correction: 修正状态 stale（${staleness.reason}）—— 请重建 correction`);
    return 1;
  }

  const results: CheckResult[] = [];
  const ctx = buildAdhocCheckContext(projectRoot, harnessRoot, frameworkRoot);
  const ts = new Date().toISOString().replace(/[:.]/g, '-');
  const outDir = standaloneReportDir(projectRoot, frameworkRoot, path.relative(projectRoot, path.join(adhocReportsRoot(projectRoot), ts)));

  const explicitTargets = (Array.isArray(state.target_files) ? state.target_files : []).flatMap(file => {
    try { return [validateProjectRelativePath(projectRoot, file, 'correction target')]; }
    catch { return []; }
  });
  const requestedBase = resolveHarnessDiffBaseRef();
  const diff = diffChangedFilesWithStatus({ projectRoot, baseRef: requestedBase ?? 'HEAD' });
  // The recorded start helps discover committed candidates. The actual analyzer always reads current bytes.
  const history = !explicitTargets.length && !requestedBase && /^([a-f0-9]{40}|[a-f0-9]{64})$/i.test(state.base_commit)
    && diff.baseSha !== state.base_commit ? diffChangedFilesWithStatus({ projectRoot, baseRef: state.base_commit }) : undefined;
  const changedFiles = [...new Set([...diff.entries, ...(history?.entries ?? [])].map(entry => entry.path))].sort();
  results.push({
    id: 'adhoc_changed_files',
    category: 'traceability',
    description: '当前修正的工作区差异候选',
    severity: 'MINOR',
    status: diff.executed ? 'PASS' : 'WARN',
    details: diff.executed ? `比较 ${diff.baseRef}，发现 ${changedFiles.length} 个候选${history?.executed ? '，含修正开始后提交的路径' : ''}。`
      : `当前比较未取得：${diff.error ?? 'Git 不可用'}`,
  });

  const lookup = reverseLookupTouchedModules(projectRoot, explicitTargets.length ? explicitTargets : changedFiles);
  results.push({
    id: 'adhoc_touched_modules',
    category: 'traceability',
    description: 'catalog 反查触及模块（记录回 correction state）',
    severity: 'MINOR',
    status: lookup.unattributed.length === 0 ? 'PASS' : 'WARN',
    details:
      lookup.unattributed.length === 0
        ? `touched modules: ${lookup.touched.length > 0 ? lookup.touched.join(', ') : '(无层内变更)'}`
        : `没有映射到 catalog 模块的工作区差异候选：${lookup.unattributed.join('、')}`,
  });

  // 3)-5) compile / lint / 架构规则 三段各自按 capability/provider 判定，互不连带
  // （codex 批次 2 review P2：compile 的 SKIP 声明不得让 lint/架构规则消失——
  //   契约是 no-feature 必跑三项，缺哪项由该项自身语义呈现）
  const host = tryLoadProfileCodingHost(ctx.resolvedProfile.profileDir);

  // 3) 编译（profile provider；SKIP 声明按 SKIP 语义）
  if (isCapabilitySkipped(ctx.resolvedProfile, 'coding.compile')) {
    results.push({
      id: 'adhoc_compile',
      category: 'structure',
      description: '编译检查（profile 声明 SKIP coding.compile）',
      severity: 'MINOR',
      status: 'PASS',
      details: 'capability SKIP：按 profile 声明跳过',
    });
  } else if (!host?.compileProject) {
    results.push({
      id: 'adhoc_compile',
      category: 'structure',
      description: '编译检查（复用 profile coding host）',
      severity: 'BLOCKER',
      status: 'FAIL',
      details: '宿主 profile 未提供 coding-host-rules；无法验证可编译性（fail-closed）',
    });
  } else {
    try {
      const { checks: rs } = host.compileProject({ projectRoot, frameworkRoot, harnessRoot, resolvedProfile: ctx.resolvedProfile, reportDir: outDir });
      results.push(...rs.map((r) => ({ ...r, id: r.id.startsWith('adhoc_') ? r.id : `adhoc_${r.id}` })));
    } catch (err) {
      results.push({
        id: 'adhoc_compile',
        category: 'structure',
        description: '编译检查执行失败',
        severity: 'BLOCKER',
        status: 'FAIL',
        details: (err as Error).message,
      });
    }
  }

  // 4) lint（独立判定：capability SKIP > provider 在场 > 可见缺项 WARN）
  if (isCapabilitySkipped(ctx.resolvedProfile, 'coding.lint')) {
    results.push({
      id: 'adhoc_lint',
      category: 'structure',
      description: 'lint 检查（profile 声明 SKIP coding.lint）',
      severity: 'MINOR',
      status: 'PASS',
      details: 'capability SKIP：按 profile 声明跳过',
    });
  } else if (host && typeof host.checkCodingLint === 'function') {
    try {
      const rs = await host.checkCodingLint(ctx);
      results.push(...rs.map((r) => ({
        ...r,
        id: r.id.startsWith('adhoc_') ? r.id : `adhoc_${r.id}`,
        source: r.source ?? 'profile_coding_host_lint',
      })));
    } catch (err) {
      results.push({
        id: 'adhoc_lint',
        category: 'structure',
        description: 'lint 检查执行失败',
        severity: 'MAJOR',
        status: 'FAIL',
        details: (err as Error).message,
      });
    }
  } else {
    results.push({
      id: 'adhoc_lint',
      category: 'structure',
      description: 'lint 检查（宿主未提供 provider）',
      severity: 'MAJOR',
      status: 'WARN',
      details: '宿主 profile 未提供 checkCodingLint——可见缺项，不阻断',
    });
  }

  const architectureRequired = state.touched_layers.includes('coding');
  const declaration = { category: 'structure' as const, description: '架构规则检查（模块内分层和跨模块出口）' };
  const missingArchitecture = (details: string, affected_files?: string[]): void => {
    results.push({ id: 'adhoc_architecture_rules', ...declaration, severity: 'BLOCKER', status: 'SKIP', failure_kind: 'capability_missing', details, affected_files });
  };
  if (!loadArchitectureDsl(projectRoot)) {
    results.push({ id: 'adhoc_architecture_rules', ...declaration, severity: 'MINOR', status: 'SKIP', details: `${ARCHITECTURE_UNCONFIGURED}，本项未核验。`,
      structured: { applicability: CHECK_NOT_APPLICABLE_MARKER } });
  } else if (!host) {
    if (architectureRequired) missingArchitecture('当前 profile 未提供架构检查所需的源码类型。');
    else results.push({ id: 'adhoc_architecture_rules', ...declaration, severity: 'MINOR', status: 'SKIP', details: '当前修正未涉及编码且没有源码分析能力。' });
  } else {
    const suffixes = host.sourceFileSuffixes.map(suffix => suffix.startsWith('.') ? suffix : `.${suffix}`);
    const candidates = explicitTargets.length ? explicitTargets : lookup.matched;
    const sources = [...new Set(candidates.filter(file => suffixes.some(suffix => file.endsWith(suffix)) || isProgramSource(file)))];
    try {
      const present = sources.filter(file => fs.statSync(path.resolve(projectRoot, file), { throwIfNoEntry: false })?.isFile());
      const { analyzed, inner, modules, unread, unresolved: undecided } = judgeArchitecture(projectRoot, present, host.openSourceReferences && (() => host.openSourceReferences!(projectRoot)))!;
      if (analyzed.length === 0) {
        if (architectureRequired) missingArchitecture(['本次修正的架构检查缺少可核验的源码目标。编译和 lint 结果单独保留。', ...unread].join('\n'), sources);
        else results.push({ id: 'adhoc_architecture_rules', ...declaration, severity: 'MINOR', status: 'SKIP', details: unread.join('\n') || '该修正没有需要检查的源码改动。' });
      } else {
        const violations = [...inner, ...modules];
        const missing = sources.filter(file => !present.includes(file));
        const affected = [...new Set([...violations.map(violation => violation.file), ...missing])];
        const detail = violations.slice(0, 10).map(violation => violation.message).join('\n');
        if (violations.length && explicitTargets.length) {
          results.push({ id: 'adhoc_architecture_rules', ...declaration, severity: 'BLOCKER', status: 'FAIL', details: detail, affected_files: affected });
        } else if (violations.length || missing.length) {
          const unresolved = [
            violations.length ? '候选中发现架构问题，尚未确认这些路径属于本次修正。' : '',
            missing.length ? `未取得源码原件：${missing.join('、')}。` : '',
            detail,
          ].filter(Boolean).join('\n');
          if (architectureRequired || explicitTargets.length) missingArchitecture(unresolved, affected);
          else results.push({ id: 'adhoc_architecture_rules', ...declaration, severity: 'MAJOR', status: 'WARN', details: unresolved, affected_files: affected });
        } else {
          const scope = `${analyzed.length} 个${explicitTargets.length ? '本次目标' : '可映射候选'}源码文件`;
          const open = [...unread, ...undecided];
          results.push({ id: 'adhoc_architecture_rules', ...declaration, severity: 'BLOCKER', affected_files: analyzed, ...(open.length
            ? { status: 'WARN' as const, details: `已核验 ${scope}，以下内容无法判定，不能证明符合架构规则：\n${open.slice(0, 10).join('\n')}` }
            : { status: 'PASS' as const, details: `已核验 ${scope}。` }) });
        }
      }
    } catch (error) {
      if (explicitTargets.length) results.push({ id: 'adhoc_architecture_rules', ...declaration, severity: 'BLOCKER', status: 'FAIL', details: (error as Error).message });
      else missingArchitecture(`候选源码分析未完成：${(error as Error).message}`, sources);
    }
  }

  // 6) 验证转嫁禁令：touched 含验证层而宿主无 device 能力 → 诚实 capability defer。
  const touchesVerification = state.touched_layers.some((l) => VERIFICATION_CATEGORIES.has(l));
  if (touchesVerification) {
    const deviceSkipped =
      isCapabilitySkipped(ctx.resolvedProfile, 'device_test.run') ||
      !ctx.resolvedProfile.capabilities['device_test.run']?.provider ||
      ctx.resolvedProfile.capabilities['device_test.run']?.provider === 'none';
    if (deviceSkipped) {
      results.push({
        id: 'adhoc_verification_evidence',
        category: 'traceability',
        description: '验证转嫁禁令：修正触及验证层但宿主无 device 验证能力',
        severity: 'BLOCKER',
        status: 'FAIL',
        details:
          '修正声明触及验证层，但当前宿主无 device_test.run 能力，agent 不得以"已自测"替代；' +
          '请在具备 device 能力的 provider/profile 环境重跑。该缺口是 capability-missing，不接受人工签名替代。',
        failure_kind: 'toolchain',
        blocking_class: 'device_toolchain',
        actionability: 'toolchain_blocked',
      });
    } else {
      results.push({
        id: 'adhoc_verification_evidence',
        category: 'traceability',
        description: '验证层 evidence 能力在场（device_test.run 可用）',
        severity: 'MINOR',
        status: 'PASS',
        details: 'revalidate 的 testing 证据沿用 device-testing 即席报告契约。',
      });
    }
  }

  // 报告落盘（确定性路径，不落 features_dir；不建临时假 feature 目录）
  fs.mkdirSync(outDir, { recursive: true });
  const verdict = resolveVerdictFromChecks(results);
  const generatedAt = new Date().toISOString();
  fs.writeFileSync(
    path.join(outDir, 'correction-report.json'),
    JSON.stringify(
      {
        schema_version: '1.0',
        verdict,
        generated_at: generatedAt,
        base_commit: state.base_commit,
        touched_modules: lookup.touched,
        results,
      },
      null,
      2,
    ) + '\n',
    'utf-8',
  );
  const mdLines = [
    `# Adhoc Correction Report（no-feature）`,
    '',
    `- verdict: **${verdict}**`,
    `- generated_at: ${generatedAt}`,
    `- base_commit: ${state.base_commit}`,
    `- touched_modules: ${lookup.touched.join(', ') || '(none)'}`,
    '',
    '## Revalidate 结果',
    '',
    ...results.map(
      (r) => `- [${r.status}] ${r.id}（${r.severity}）：${(r.details ?? '').split('\n')[0]}`,
    ),
    '',
  ];
  fs.writeFileSync(path.join(outDir, 'correction-report.md'), mdLines.join('\n'), 'utf-8');

  // touched modules 记录回 state（catalog 反查结果）
  writeCorrectionState(projectRoot, { ...state, touched_modules: lookup.touched });

  console.log(`${verdict === 'PASS' ? '✅' : verdict === 'INCOMPLETE' ? '⏳' : '❌'} adhoc-correction: verdict=${verdict}`);
  console.log(`   报告: ${path.relative(projectRoot, outDir).replace(/\\/g, '/')}/correction-report.md`);
  for (const result of results) {
    if (isBlockingCheck(result)) console.error(`   BLOCKER ${result.id}: ${(result.details ?? '').split('\n')[0]}`);
    else if (isRequiredCheckGap(result)) console.error(`   欠验 ${result.id}: ${(result.details ?? '').split('\n')[0]}`);
  }
  return verdict === 'PASS' ? 0 : 1;
}
