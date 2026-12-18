import * as path from 'path';
import * as fs from 'fs';
import { spawnSync } from 'child_process';
import minimist from 'minimist';
import { loadFrameworkConfig, resolvePaths, featurePhaseReportsDir } from './config';
import { dispatchLifecycleHooks, type HookDispatchPayload, type HookEventName } from './hooks-dispatcher';
import { loadPhaseRuleWithOverlays, loadResolvedProfile } from './profile-loader';
import { detectRepoLayout, inferRepoLayout } from './repo-layout';
import { resolveWorkflowSpec } from './workflow-loader';
import { runCapabilityPreflight, emitHarnessPreflightGap } from './scripts/utils/capability-preflight';
import { collectDisclosedFailures, isRequiredCheckGap } from './scripts/utils/check-disposition';
import { evaluateConfigPlacementGate } from './scripts/utils/config-placement-gate';
import { runAdhocCorrection } from './scripts/utils/correction-commands';
import { checkExtensionBindingProduces, checkExtensionManifest, preparePhaseExtensionInputs } from './scripts/utils/extension-runtime';
import { FEATURE_AUTHOR_AT } from './scripts/utils/knowledge-context';
import { runProcessIntegrityPreflight } from './scripts/utils/process-integrity';
import { deriveSummaryVerdictLattice, resolveEffectiveVerdict, SUMMARY_SCHEMA_VERSION_CURRENT, validateSummaryV11 } from './scripts/utils/quality-axes';
import { generateScriptReport, printReportToConsole } from './scripts/utils/report-generator';
import { runExplicitRequest } from './scripts/utils/request-phase';
import { SpecLoader } from './scripts/utils/spec-loader';
import { buildSummaryBlockers } from './scripts/utils/summary-blockers';
import { GLOBAL_FEATURE_SENTINEL, isCheckNotApplicable, type CheckContext, type CheckResult, type HarnessRunSummary, type Phase,
  type PhaseChecker, type ScriptReport } from './scripts/utils/types';

const args = minimist(process.argv.slice(2), {
  string: ['phase', 'feature', 'adapter', 'workflow', 'request-file', 'report-dir', 'project-root', 'framework-root',
    'module', 'term', 'package-path', 'path', 'session-ref', 'target', 'test-target', 'cases', 'test-plan',
    'allow-test-write', 'baseline', 'owner-feature', 'correction-request', 'q-requirement', 'q-contract', 'q-code'],
  boolean: ['list', 'help', 'verbose', 'summary', 'failures-only', 'adhoc-correction', 'prepare-request', 'force-device'],
  alias: { p: 'phase', f: 'feature', l: 'list', h: 'help', v: 'verbose' },
});

function printHelp(): void {
  console.log(`Maison Harness
  npx ts-node harness-runner.ts --phase <project-check> [--project-root <root>]
  npx ts-node harness-runner.ts --phase <review|ut|testing> --request-file <file> --report-dir <dir>
  npx ts-node harness-runner.ts --phase <review|ut|testing> --prepare-request [--session-ref <ref> | --target <file>]
  npx ts-node harness-runner.ts --list
  npm run compile -- --project-root <root> --json
  Use goal-mode for complete delivery.`);
}

/**
 * Tier_1：若 harness 自身 npm 未安装，部分环境下顶层 import 仍可能侥幸启动；
 * 在正式进入 phase 逻辑前做确定性探测，给出可读报错或按需自动安装。
 */
function ensureHarnessTier1DepsOrExit(): void {
  const harnessRoot = __dirname;
  const marker = path.join(harnessRoot, 'node_modules', 'ts-node', 'package.json');
  if (fs.existsSync(marker)) {
    return;
  }

  if (process.env.HARNESS_AUTO_NPM_INSTALL === '1') {
    console.error('[harness] HARNESS_AUTO_NPM_INSTALL=1 → 正在 framework/harness 执行 npm install ...');
    const npmCmd = process.platform === 'win32' ? 'npm.cmd' : 'npm';
    const result = spawnSync(npmCmd, ['install'], {
      cwd: harnessRoot,
      stdio: 'inherit',
      env: process.env,
    });
    if (result.status !== 0) {
      process.exit(result.status ?? 1);
    }
    if (!fs.existsSync(marker)) {
      console.error(
        '[harness] npm install 已结束但仍未检测到 ts-node；请见 framework/skills/reference/host-harness-readiness.md'
      );
      process.exit(1);
    }
    return;
  }

  console.error(
    '[harness] Tier_1 缺失：未检测到 framework/harness/node_modules/ts-node（请先安装 harness npm 依赖）。\n' +
      '  cd framework/harness && npm install\n' +
      '  SSOT: framework/skills/reference/host-harness-readiness.md\n' +
      '  可选（自担 registry/联网策略）：HARNESS_AUTO_NPM_INSTALL=1 cd framework/harness && npx ts-node harness-runner.ts ...'
  );
  process.exit(1);
}

// --------------------------------------------------------------------------
// 主流程
// --------------------------------------------------------------------------

async function main(): Promise<void> {
  ensureHarnessTier1DepsOrExit();
  if (args.help) { printHelp(); return; }
  const harnessRoot = __dirname;
  const layout = typeof args['project-root'] === 'string' ? inferRepoLayout(path.resolve(args['project-root'])) : detectRepoLayout(harnessRoot);
  const { projectRoot, frameworkRel, kind: layoutKind } = layout;
  const frameworkRoot = typeof args['framework-root'] === 'string' ? path.resolve(args['framework-root']) : layout.frameworkRoot;
  if (args['request-file'] !== undefined || args['report-dir'] !== undefined || args['prepare-request'] || args['session-ref'] !== undefined
    || args.target !== undefined || args['test-target'] !== undefined) {
    process.exitCode = await runExplicitRequest({ args, projectRoot, frameworkRoot });
    return;
  }
  if (fs.realpathSync(frameworkRoot) !== fs.realpathSync(layout.frameworkRoot)) throw new Error('--framework-root 与项目 layout 不一致');
  if (args['adhoc-correction']) { process.exitCode = await runAdhocCorrection(projectRoot, harnessRoot, frameworkRoot); return; }
  const config = loadFrameworkConfig(projectRoot);
  const workflow = resolveWorkflowSpec(projectRoot, { config, frameworkRoot,
    workflowOverride: typeof args.workflow === 'string' ? args.workflow : undefined });
  const globals = workflow.artifacts.filter(artifact => artifact.scope === 'global').map(artifact => artifact.id);
  if (args.list) { console.log(globals.join(', ')); return; }
  const phase = String(args.phase ?? '') as Phase;
  if (!globals.includes(phase)) {
    console.error('请指定项目检查（' + globals.join(', ')
      + '）；实现用 coding，编译用 npm run compile，审查、UT 和真机用具名 request，完整交付用 goal-mode。');
    process.exitCode = 1;
    return;
  }
  const feature = typeof args.feature === 'string' ? args.feature : GLOBAL_FEATURE_SENTINEL;
  for (const [flag, allowed] of Object.entries({ module: ['catalog', 'glossary', 'module-graph'], term: ['glossary'], 'package-path': ['module-graph'], path: ['docs'] })) {
    if (args[flag] !== undefined && (!allowed.includes(phase) || typeof args[flag] !== 'string' || !args[flag].trim())) {
      throw new Error('--' + flag + ' 不适用于本次检查或值为空');
    }
  }
  if (args['package-path'] && !args.module) throw new Error('--package-path 需要 --module');
  const initInternal = process.env.HARNESS_INIT_INTERNAL_GLOBAL_RUN === '1' && (phase === 'catalog' || phase === 'glossary');
  if (phase !== 'init' && phase !== 'docs' && !initInternal) {
    const placement = evaluateConfigPlacementGate(projectRoot);
    if (!placement.ok) throw new Error(placement.message);
    const preflight = runCapabilityPreflight(projectRoot, phase, loadResolvedProfile(projectRoot, config, frameworkRoot));
    if (!preflight.ok) {
      emitHarnessPreflightGap(projectRoot, phase, preflight);
      console.error(`[${preflight.code}] ${preflight.message}\n${preflight.guidance_install}\n${preflight.guidance_stop}`);
      process.exitCode = 1;
      return;
    }
  }
  const preparedExtensions = phase === 'extensions' ? undefined : preparePhaseExtensionInputs(projectRoot, frameworkRoot, [phase], 'check');
  const resolvedProfile = loadResolvedProfile(projectRoot, config, frameworkRoot, preparedExtensions);
  const paths = resolvePaths(projectRoot, frameworkRoot);
  const loader = new SpecLoader(projectRoot, paths.phaseRulesDir, paths.featuresDir, frameworkRoot);
  const phaseRule = loadPhaseRuleWithOverlays(phase, loader.loadPhaseRule(phase), resolvedProfile);
  const context: CheckContext = { phase, feature, projectRoot, frameworkRoot, frameworkRel, harnessRoot, layoutKind, resolvedProfile,
    phaseRule, featureSpec: { feature }, docsCommitted: config.paths.docs_committed ?? false,
    adapter: typeof args.adapter === 'string' ? args.adapter : undefined,
    module: args.module, term: args.term, packagePath: args['package-path'], docPath: args.path };
  const lifecycle = async (event: HookEventName, extra?: Partial<Pick<HookDispatchPayload, 'checkScript' | 'violation'>>) =>
    (await dispatchLifecycleHooks(harnessRoot, event, { projectRoot, phase, feature, resolvedProfileName: resolvedProfile.name,
      hookEvent: event, ...extra }, resolvedProfile, { enabled: config.lifecycle_hooks_enabled !== false, timeoutMs: 30000 })).hookCheckResults;
  const checkScript = `check-${phase}.ts`;
  const checks = [...runProcessIntegrityPreflight({ projectRoot, harnessDir: harnessRoot }),
    ...await lifecycle('pre_phase'), ...await lifecycle('pre_check', { checkScript }),
    ...checkExtensionManifest(resolvedProfile.extensionBundle),
    ...checkExtensionBindingProduces({ bundle: resolvedProfile.extensionBundle, projectRoot, phase, at: FEATURE_AUTHOR_AT }),
    ...await runScriptHarness(harnessRoot, context), ...await lifecycle('post_check', { checkScript })];
  for (const violation of checks.filter(check => check.status === 'FAIL' && (check.severity === 'BLOCKER' || check.severity === 'MAJOR'))) {
    checks.push(...await lifecycle('on_violation', { violation: { ruleId: violation.id, severity: violation.severity, details: violation.details ?? '' } }));
  }
  for (const event of ['pre_verifier', 'on_context_load', 'post_verifier', 'post_phase'] as const) checks.push(...await lifecycle(event));
  const report = generateScriptReport(harnessRoot, phase, feature, projectRoot, checks, frameworkRoot);
  const summary = writeProjectCheckSummary(projectRoot, report, frameworkRoot);
  printReportToConsole(report, { failuresOnly: Boolean(args['failures-only']) || !Boolean(args.verbose), verdict: summary.verdict });
  if (args.summary || args['failures-only']) printStableSummary(summary);
  process.exitCode = summary.verdict === 'PASS' ? 0 : 1;
}

async function runScriptHarness(harnessRoot: string, context: CheckContext): Promise<CheckResult[]> {
  const checkerPath = path.join(harnessRoot, 'scripts', `check-${context.phase}.ts`);

  if (!fs.existsSync(checkerPath)) {
    console.log(`   ⊘ 脚本检查器 check-${context.phase}.ts 尚未实现，跳过脚本检查`);
    return [{
      id: `${context.phase}_checker_not_found`,
      category: 'structure',
      description: `check-${context.phase}.ts 检查脚本尚未实现`,
      severity: 'MINOR',
      status: 'SKIP',
      details: `脚本检查器文件 ${checkerPath} 不存在，所有脚本检查项跳过。`,
    }];
  }

  try {
    if (!context.reportReconcileOnly) {
      try {
        const hdc = require('./scripts/utils/hdc-runner') as {
          resetHdcUsed?: () => void;
        };
        hdc.resetHdcUsed?.();
      } catch {
        /* non-hmos profile — no hdc shim */
      }
    }

    const checkerModule = require(checkerPath);
    const checker: PhaseChecker = checkerModule.default || checkerModule.checker || checkerModule;

    if (typeof checker.check !== 'function') {
      console.error(`   ✗ check-${context.phase}.ts 未导出有效的检查器 (需要 { check(ctx): Promise<CheckResult[]> })`);
      return [{
        id: `${context.phase}_checker_invalid`,
        category: 'structure',
        description: `check-${context.phase}.ts 导出格式无效`,
        severity: 'MINOR',
        status: 'SKIP',
        details: '检查器必须导出 { phase, check(ctx) } 或 default export。',
      }];
    }

    console.log(`   ▶ 执行 check-${context.phase}.ts ...`);
    return await checker.check(context);
  } catch (err) {
    console.error(`   ✗ 执行 check-${context.phase}.ts 时出错: ${(err as Error).message}`);
    return [{
      id: `${context.phase}_checker_error`,
      category: 'structure',
      description: `check-${context.phase}.ts 执行异常`,
      severity: 'BLOCKER',
      status: 'FAIL',
      details: (err as Error).message,
    }];
  } finally {
    if (!context.reportReconcileOnly) {
      try {
        const hdc = require('./scripts/utils/hdc-runner') as {
          killHdcServerIfUsed?: (projectRoot?: string) => {
            used: boolean;
            attempted: boolean;
            ok: boolean;
            exitCode: number | null;
            error: string | null;
            policy: { source: string; shouldKill: boolean };
            skipped_reason?: string;
          };
          writeHdcCleanupArtifact?: (
            reportsDir: string,
            cleanup: {
              used: boolean;
              attempted: boolean;
              ok: boolean;
              exitCode: number | null;
              error: string | null;
              policy: { source: string; shouldKill: boolean };
              skipped_reason?: string;
            },
          ) => string | null;
        };
        const cleanup = hdc.killHdcServerIfUsed?.(context.projectRoot);
        if (cleanup && (cleanup.used || cleanup.attempted)) {
          const reportsDir = featurePhaseReportsDir(
            context.projectRoot,
            context.feature,
            context.phase,
            context.frameworkRoot,
          );
          const artifact = hdc.writeHdcCleanupArtifact?.(reportsDir, cleanup);
          const skip = cleanup.skipped_reason ? ` skipped=${cleanup.skipped_reason}` : '';
          const artifactRel = artifact
            ? path.relative(context.projectRoot, artifact).replace(/\\/g, '/')
            : 'write_failed';
          console.log(
            `   hdc daemon cleanup: kill_attempted=${cleanup.attempted} ok=${cleanup.ok} policy_source=${cleanup.policy.source}${skip} artifact=${artifactRel}`,
          );
        }
      } catch {
        /* non-hmos profile */
      }
    }
  }
}

function writeProjectCheckSummary(projectRoot: string, report: ScriptReport, frameworkRoot: string): HarnessRunSummary {
  const dir = featurePhaseReportsDir(projectRoot, report.feature, report.phase, frameworkRoot);
  const rel = (name: string) => path.relative(projectRoot, path.join(dir, name)).replace(/\\/g, '/');
  const lattice = deriveSummaryVerdictLattice(
    report.checks, { phase: report.phase, visualApplicable: false, assetApplicable: false },
  );
  const { verdict, mismatch } = resolveEffectiveVerdict({
    pre: lattice.pre_projection_verdict, post: lattice.projected_verdict, legacy: report.summary.verdict,
  });
  const hasMissingCheck = report.checks.some(check => isRequiredCheckGap(check));
  const excerpt = (value: string | undefined, max: number) => (value ?? '').slice(0, max);
  const blockers = buildSummaryBlockers(report.checks, excerpt, () => undefined);
  const summary: HarnessRunSummary = {
    schema_version: SUMMARY_SCHEMA_VERSION_CURRENT,
    phase: report.phase,
    feature: report.feature,
    verdict,
    report_validity: lattice.report_validity,
    quality_axes: lattice.quality_axes,
    release_readiness: hasMissingCheck ? 'BLOCKED' : lattice.release_readiness,
    completion_status: hasMissingCheck ? 'INCOMPLETE' : lattice.completion_status,
    blocker_count: blockers.length,
    fail_count: report.summary.fail,
    warn_count: report.summary.warn,
    script_report: rel('script-report.json'),
    summary_json: rel('summary.json'),
    run_statuses: [],
    readiness_signals: mismatch ? [{ id: 'quality_axes_projection_mismatch', status: 'incomplete',
      message: '项目检查原始判定与报告投影不同，已按更严结果记录。' }] : [],
    blocking_skips: report.checks.filter(check => check.status === 'SKIP' && check.severity === 'BLOCKER' && !isCheckNotApplicable(check))
      .map(check => ({ id: check.id, blocking_class: check.blocking_class, details_excerpt: excerpt(check.details ?? '', 500), suggestion: check.suggestion })),
    blockers,
    disclosed_failures: collectDisclosedFailures(report.checks),
    next_action: verdict === 'PASS' ? 'done' : 'inspect_project_check',
    closure_status: verdict === 'PASS' ? 'closed' : 'open',
    assurance: report.assurance,
    capability_resolutions: report.capability_resolutions ?? [],
    capability_resolution_contract_fingerprint: report.capability_resolution_contract_fingerprint ?? null,
    generated_at: new Date().toISOString(),
  };
  const errors = validateSummaryV11(summary);
  if (errors.length) throw new Error('[quality-axes] 项目检查摘要契约违反：' + errors.join('；'));
  atomicWriteJson(path.join(dir, 'summary.json'), summary);
  return summary;
}

function atomicWriteJson(absPath: string, value: unknown): void {
  const tmp = `${absPath}.tmp`;
  fs.writeFileSync(tmp, JSON.stringify(value, null, 2), 'utf-8');
  fs.renameSync(tmp, absPath);
}

function printStableSummary(summary: HarnessRunSummary): void {
  console.log('');
  console.log('HARNESS_SUMMARY');
  console.log(`phase=${summary.phase}`);
  console.log(`feature=${summary.feature}`);
  console.log(`verdict=${summary.verdict}`);
  console.log(`blocker_count=${summary.blocker_count}`);
  console.log(`summary_json=${summary.summary_json}`);
  console.log(`next_action=${summary.next_action}`);
  if (summary.closure_status) {
    console.log(`closure_status=${summary.closure_status}`);
  }
  if (summary.compile_first_error) {
    const e = summary.compile_first_error;
    const loc = e.file ? `${e.file}${e.line != null ? ':' + e.line : ''}` : '(no file)';
    console.log(`compile_first_error=${loc} — ${e.message}${e.kind ? ` [${e.kind}]` : ''}`);
  }
  if (summary.run_statuses.length > 0) {
    console.log('run_statuses:');
    for (const status of summary.run_statuses) {
      console.log(`  - ${status.id}: ${status.status}${typeof status.can_claim_done === 'boolean' ? `, can_claim_done=${status.can_claim_done ? 'YES' : 'NO'}` : ''}`);
    }
  }
  if (summary.blockers.length > 0) {
    console.log('blockers:');
    for (const b of summary.blockers) {
      console.log(`  - ${b.id}${b.classification ? ` (${b.classification})` : ''}`);
    }
  }
  // plan f7045213 §4.3：被披露（不阻断）的失败在控制台渲染一次——没人看清单等于没处理。
  if (summary.disclosed_failures?.length) {
    console.log('disclosed_failures:');
    for (const d of summary.disclosed_failures) {
      console.log(`  - ${d.id} [${d.protects}/${d.severity}]: ${d.details_excerpt.split('\n')[0]}`);
    }
  }
  // codex P2：readiness_signals 此前只写 summary.json、从不打印——PASS 场景下的"值得单独提醒"
  // 信号（如 fidelity_capability_clamped）用户永远看不到。通用打印，非仅本次改动的信号受益。
  if (summary.readiness_signals.length > 0) {
    console.log('readiness_signals:');
    for (const s of summary.readiness_signals) {
      console.log(`  - ${s.id} [${s.status}]: ${s.message}`);
    }
  }
  console.log('END_HARNESS_SUMMARY');
}

if (require.main === module) {
  main().catch(err => {
    console.error('致命错误:', err);
    process.exit(2);
  });
}
